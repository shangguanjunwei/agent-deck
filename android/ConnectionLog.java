package local.codex.deck;

import org.json.JSONArray;
import org.json.JSONObject;
import java.io.EOFException;
import java.net.*;
import java.security.cert.CertificateException;
import java.util.*;
import javax.net.ssl.SSLException;
import javax.net.ssl.SSLHandshakeException;
import javax.net.ssl.SSLPeerUnverifiedException;

/** One bounded history and outbox per paired computer. Never accept user text or request bodies. */
final class ConnectionLog {
    interface Store { void save(String data); }
    static final int HISTORY=180, OUTBOX=48;
    static final class Poll {
        final String rid=UUID.randomUUID().toString().replace("-","").substring(0,16);
        final long began;
        final ArrayList<JSONObject> batch=new ArrayList<>(3);
        String step="connect";
        int http;
        Poll(long start){began=start;}
    }
    private final Store store;
    private final ArrayList<JSONObject> events=new ArrayList<>(),outbox=new ArrayList<>();
    private String network="unknown",previousError="";
    private long previousStart=-1,lastGood=-1,lastGoodWall=0,lastGoodMs=0,firstBad,lastErrorAt,lastSlow=-1;
    private String lastId="",lastTransport="";
    private int attempts;
    private String previousCounts="",lastResult="-";
    private boolean closed;

    ConnectionLog(Store store,String saved,String net){
        this.store=store;
        network=net;
        try{
            if(!saved.isEmpty()){
                JSONObject data=new JSONObject(saved);
                restore(data.optJSONArray("events"),events,HISTORY);
                restore(data.optJSONArray("outbox"),outbox,OUTBOX);
                for(JSONObject event:events)if("sessions".equals(event.optString("e")))previousCounts=event.optString("counts");
            }
        }catch(Exception ignored){}
        mark("start");
    }
    private void restore(JSONArray list,List<JSONObject> dest,int cap){
        if(list==null)return;
        for(int i=Math.max(0,list.length()-cap);i<list.length();i++){
            JSONObject row=list.optJSONObject(i);
            if(row!=null)dest.add(row);
        }
    }
    private void save(){
        if(closed)return;
        try{
            store.save(new JSONObject().put("events",new JSONArray(events)).put("outbox",new JSONArray(outbox)).toString());
        }catch(Exception ignored){}
    }
    private static JSONObject row(long t,String e,String n,String rid,long duration,int count) throws Exception{
        JSONObject obj=new JSONObject().put("t",t).put("e",e).put("n",n);
        if(!rid.isEmpty())obj.put("r",rid);
        if(duration>=0)obj.put("d",Math.min(duration,999999999999L));
        if(count>0)obj.put("a",Math.min(count,10000000));
        return obj;
    }
    private void add(JSONObject item){
        if(closed)return;
        events.add(item);
        if(events.size()>HISTORY)events.remove(0);
        if(outbox.size()>=OUTBOX){
            // Preserve the first failure and network changes during a long outage when possible.
            int discard=0;
            for(int i=1;i<outbox.size();i++){
                if("failed".equals(outbox.get(i).optString("e"))){discard=i;break;}
            }
            outbox.remove(discard);
        }
        outbox.add(item);
    }
    synchronized void mark(String event){
        try{add(row(System.currentTimeMillis(),event,network,"",-1,0));save();}
        catch(Exception ignored){}
    }
    // Older companions only acknowledge known events. Keep repair diagnostics local.
    synchronized void markRepair(boolean accepted){
        if(closed)return;
        try{
            events.add(row(System.currentTimeMillis(),accepted?"wifi_retry":"wifi_blocked",network,"",-1,0));
            if(events.size()>HISTORY)events.remove(0);
            save();
        }catch(Exception ignored){}
    }
    synchronized void network(String net){
        network=net;mark("network");
    }
    synchronized void close(){closed=true;}
    synchronized String sessionCounts(){return previousCounts.isEmpty()?"-":previousCounts;}
    synchronized String lastResult(){return lastResult;}
    private boolean recordSessions(JSONObject response,long wall) throws Exception{
        int running=0,waiting=0,uncertain=0;
        JSONArray items=response.getJSONArray("items");
        for(int i=0;i<items.length();i++){
            JSONObject card=items.optJSONObject(i);
            if(card==null)continue;
            switch(card.optString("status")){
                case "run":running++;break;
                case "ask":case "reply":waiting++;break;
                case "unknown":case "quiet":uncertain++;break;
            }
        }
        int total=Math.max(items.length(),response.optInt("totalSessions",items.length()));
        String counts=running+"/"+waiting+"/"+uncertain+"/"+total;
        if(counts.equals(previousCounts))return false;
        previousCounts=counts;
        events.add(row(wall,"sessions",network,"",-1,0).put("counts",counts));
        if(events.size()>HISTORY)events.remove(0);
        return true;
    }
    synchronized String view(){
        try{
            return new JSONObject().put("events",new JSONArray(events)).put("n",network)
                .put("ok",lastGoodWall).put("ms",lastGoodMs).put("pending",outbox.size()).toString();
        }catch(Exception ignored){return "{}";}
    }
    synchronized Poll begin(JSONObject body,long elapsed){
        Poll p=new Poll(elapsed);
        try{
            long wall=System.currentTimeMillis();
            if(previousStart>=0&&elapsed-previousStart>=9000){
                add(row(wall,"stalled",network,p.rid,elapsed-previousStart,0));save();
            }
            previousStart=elapsed;
            body.put("rid",p.rid).put("pms",wall);
            for(int i=0;i<Math.min(3,outbox.size());i++)p.batch.add(outbox.get(i));
            if(!p.batch.isEmpty())body.put("diag",new JSONArray(p.batch));
        }catch(Exception ignored){}
        return p;
    }
    static String cause(Throwable e,int http){
        if(http==401)return "auth";
        if(http>=400)return "http";
        String result="io";
        for(int i=0;i<8&&e!=null;i++,e=e.getCause()){
            if(e instanceof CertificateException||e instanceof SSLPeerUnverifiedException)return "certificate";
            if(e instanceof SocketTimeoutException)return "timeout";
            if(e instanceof NoRouteToHostException||e instanceof UnknownHostException)return "route";
            if(e instanceof SSLException)result="tls";
            else if(e instanceof SocketException||"android.system.ErrnoException".equals(e.getClass().getName())){
                // Some Android versions wrap ECONNREFUSED and network errors in ConnectException.
                // Only keep the category. The message itself can contain an address.
                String msg=String.valueOf(e.getMessage()).toUpperCase(Locale.ROOT);
                if(msg.contains("ECONNREFUSED")||msg.contains("CONNECTION REFUSED"))return "refused";
                if(msg.contains("EHOSTUNREACH")||msg.contains("ENETUNREACH")||msg.contains("ENETDOWN")||
                    msg.contains("NO ROUTE TO HOST")||msg.contains("NETWORK IS UNREACHABLE"))return "route";
                if(msg.contains("ETIMEDOUT"))return "timeout";
                if("io".equals(result)&&!(e instanceof ConnectException))result="reset";
            }else if(e instanceof EOFException&&"io".equals(result))result="reset";
        }
        return result;
    }
    synchronized void finish(Poll p,JSONObject response,Throwable failure,long elapsed){
        if(p==null||closed)return;
        try{
            long wall=System.currentTimeMillis(),ms=Math.max(0,elapsed-p.began);
            boolean good=failure==null&&p.http==200&&response!=null&&!response.has("error")&&
                response.optJSONArray("items")!=null&&response.has("now");
            if(good){
                lastResult="ok";
                boolean changed=recordSessions(response,wall);
                if(!p.batch.isEmpty()&&p.rid.equals(response.optString("linkAck"))){
                    outbox.removeAll(p.batch);
                    changed=true;
                }
                if(attempts>0){
                    add(row(wall,"recovered",network,p.rid,Math.max(0,elapsed-(lastGood>=0?lastGood:firstBad)),attempts));
                    changed=true;
                }else if(lastGood<0){
                    add(row(wall,"first",network,p.rid,ms,0));changed=true;
                }
                if(ms>=2000&&(lastSlow<0||elapsed-lastSlow>=60000)){
                    lastSlow=elapsed;
                    add(row(wall,"slow",network,p.rid,ms,0));changed=true;
                }
                lastGood=elapsed;lastGoodWall=wall;lastGoodMs=ms;lastId=p.rid;lastTransport=network;
                attempts=0;previousError="";
                if(changed)save();
            }else{
                if(attempts==0){
                    firstBad=elapsed;
                    if(lastGood>=0)add(row(lastGoodWall,"last_ok",lastTransport,lastId,lastGoodMs,0));
                }
                attempts++;
                String reason="decode".equals(p.step)&&p.http==200?"invalid":cause(failure,p.http);
                lastResult=p.http==503?"unavailable":reason;
                String step=("tls".equals(reason)||"certificate".equals(reason)||failure instanceof SSLHandshakeException)?"tls":p.step;
                String signature=network+step+reason+p.http;
                if(attempts<=3||!signature.equals(previousError)||elapsed-lastErrorAt>=60000){
                    JSONObject item=row(wall,"failed",network,p.rid,ms,attempts).put("s",step).put("c",reason);
                    if(p.http>=100&&p.http<=599)item.put("h",p.http);
                    add(item);save();lastErrorAt=elapsed;previousError=signature;
                }
            }
        }catch(Exception ignored){}
    }
}
