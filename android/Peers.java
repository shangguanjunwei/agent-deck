package local.codex.deck;

import android.content.SharedPreferences;
import android.os.SystemClock;
import android.util.Base64;
import org.json.JSONArray;
import org.json.JSONObject;
import java.io.*;
import java.net.*;
import java.security.*;
import java.security.cert.CertificateFactory;
import java.security.cert.CertificateException;
import java.security.cert.X509Certificate;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.BooleanSupplier;
import java.util.regex.Pattern;
import javax.net.ssl.*;

/** The embedded UI only sees local route keys. Certificates and bearer tokens stay here. */
final class Peers {
    interface Sink { void send(String event,JSONObject value); }
    private final SharedPreferences prefs;
    private final Sink sink;
    private final LinkMonitor links;
    private final int clientVersion;
    private final BooleanSupplier repairAllowed;
    private final AtomicInteger sending=new AtomicInteger();
    private final Reconnect retry;
    private final LinkedHashMap<String,PC> list=new LinkedHashMap<>();
    private final ExecutorService pool=Executors.newCachedThreadPool();
    private final AtomicBoolean enrolling=new AtomicBoolean();
    private volatile Candidate proposal;
    private volatile boolean closed;
    private volatile String viewId="";
    private static final Pattern RELEASE=Pattern.compile("v?[0-9]+(?:[.][0-9]+){1,3}(?:-[A-Za-z0-9]+(?:[.-][A-Za-z0-9]+)*)?(?:[+][A-Za-z0-9]+(?:[.-][A-Za-z0-9]+)*)?");

    // The numeric 'version' in a state response is the protocol, not the installed release.
    static String reportedVersion(JSONObject state){
        if(state.has("error")||state.optJSONArray("items")==null||!(state.opt("now") instanceof Number))return "";
        Object value=state.opt("companionVersion");
        if(!(value instanceof String))return "";
        String v=(String)value;
        if(v.length()>32||!RELEASE.matcher(v).matches())return "";
        return v.startsWith("v")?v.substring(1):v;
    }

    static String id(byte[] bytes) throws Exception {
        StringBuilder b=new StringBuilder();
        for(byte x:MessageDigest.getInstance("SHA-256").digest(bytes))b.append(String.format(Locale.ROOT,"%02x",x&255));
        return b.toString();
    }
    static boolean local(String address){
        if(address==null||!address.matches("[0-9]{1,3}([.][0-9]{1,3}){3}"))return false;
        try{
            InetAddress a=InetAddress.getByName(address);
            return address.equals(a.getHostAddress()) && (a.isSiteLocalAddress()||"127.0.0.1".equals(address));
        }catch(Exception e){return false;}
    }
    static X509Certificate decode(byte[] value) throws Exception {
        return (X509Certificate)CertificateFactory.getInstance("X.509").generateCertificate(new ByteArrayInputStream(value));
    }
    static SSLSocketFactory tls(X509TrustManager manager) throws Exception {
        SSLContext ctx=SSLContext.getInstance("TLS");
        ctx.init(null,new TrustManager[]{manager},new SecureRandom());return ctx.getSocketFactory();
    }
    // The first handshake is deliberately rejected. No HTTP request, PIN or token is sent
    // until a matching fingerprint is confirmed by the user or already pinned on this phone.
    static class Capture implements X509TrustManager {
        X509Certificate leaf;
        public X509Certificate[] getAcceptedIssuers(){return new X509Certificate[0];}
        public void checkClientTrusted(X509Certificate[] chain,String authType) throws CertificateException{
            throw new CertificateException();
        }
        public void checkServerTrusted(X509Certificate[] chain,String authType) throws CertificateException{
            if(chain!=null&&chain.length>0)leaf=chain[0];
            throw new CertificateException("Enrollment only");
        }
    }
    static final class Pin extends Capture {
        final byte[] expected;
        Pin(X509Certificate cert) throws Exception {expected=cert.getEncoded();}
        @Override public void checkServerTrusted(X509Certificate[] chain,String authType) throws CertificateException {
            if(chain==null||chain.length==0||!Arrays.equals(expected,chain[0].getEncoded()))throw new CertificateException("Unknown host");
            chain[0].checkValidity();
        }
    }
    static final class PC {
        final String addr,id,token,system;
        final X509Certificate cert;
        final SSLSocketFactory factory;
        final AtomicBoolean polling=new AtomicBoolean();
        volatile String name;
        PC(String ip, X509Certificate c, String tok,String n,String os) throws Exception {
            if(!local(ip)||!tok.matches("[A-Za-z0-9_-]{32,128}"))throw new IllegalArgumentException();
            addr=ip;token=tok;cert=c;system=os;id=Peers.id(c.getEncoded());name=n;
            factory=tls(new Pin(c));
        }
        JSONObject fields(JSONObject out) throws Exception {
            return out.put("peerId",id).put("addr",addr).put("label",name).put("system",system);
        }
        JSONObject save() throws Exception {
            return fields(new JSONObject()).put("token",token).put("cert",Base64.encodeToString(cert.getEncoded(),Base64.NO_WRAP));
        }
    }
    static final class Candidate {
        final String addr,fp,key=UUID.randomUUID().toString();
        final X509Certificate cert;
        final long since=SystemClock.elapsedRealtime();
        Candidate(String ip,X509Certificate c) throws Exception {
            addr=ip;cert=c;fp=id(c.getEncoded());
        }
    }
    Peers(SharedPreferences settings,Sink target,LinkMonitor monitor,int versionCode,BooleanSupplier allowRepair) throws Exception {
        prefs=settings;sink=target;links=monitor;clientVersion=versionCode;
        repairAllowed=allowRepair;
        retry=new Reconnect(settings.getString("retry",""));
        // Only local records created by an explicit fingerprint check are trusted.
        JSONArray saved=new JSONArray(settings.getString("peers","[]"));
        for(int i=0;i<saved.length();i++){
            try{
                JSONObject p=saved.getJSONObject(i);
                PC pc=new PC(p.getString("addr"),decode(Base64.decode(p.getString("cert"),Base64.DEFAULT)),p.getString("token"),
                    p.getString("label"),p.optString("system","电脑"));
                list.put(pc.id,pc);
            }catch(Exception ignored){}
        }
        for(PC pc:list.values())links.attach(pc.id);
    }
    synchronized void persist() throws Exception {
        JSONArray all=new JSONArray();
        for(PC pc:list.values())all.put(pc.save());
        prefs.edit().putString("peers",all.toString()).remove("session").remove("host").apply();
    }
    synchronized String summary(){
        JSONArray all=new JSONArray();
        for(PC pc:list.values())try{
            all.put(pc.fields(new JSONObject()).put("lastVersion",prefs.getString("pcVersion:"+pc.id,"")));
        }catch(Exception ignored){}
        return all.toString();
    }
    // Bind the last known release to the paired certificate, even after a rename or IP change.
    private synchronized boolean acceptState(PC pc,String view,JSONObject data) throws Exception {
        if(closed||!view.equals(viewId)||list.get(pc.id)!=pc)return false;
        if(!data.has("error")&&data.optJSONArray("items")!=null&&data.opt("now") instanceof Number){
            if(retry.connected())publishRetry();
        }else recordFailure(pc,false);
        String version=reportedVersion(data),key="pcVersion:"+pc.id;
        if(!version.isEmpty()&&!version.equals(prefs.getString(key,"")))prefs.edit().putString(key,version).apply();
        data.put("companionVersion",version);
        return true;
    }
    synchronized String retryStatus(){return retry.snapshot().toString();}
    private void publishRetry(){
        JSONObject status=retry.snapshot();
        prefs.edit().putString("retry",status.toString()).apply();
        sink.send("retry",status);
    }
    synchronized boolean chooseRetry(boolean resume){
        if(closed||viewId.isEmpty()||!retry.choose(resume))return false;
        publishRetry();
        return true;
    }
    private void recordFailure(PC pc,boolean unreachable){
        if(!retry.failed(pc.id,list.size(),unreachable))return;
        if(sending.get()==0&&!enrolling.get()&&repairAllowed.getAsBoolean()&&links.canReassociate()){
            long now=System.currentTimeMillis();
            if(retry.allowWifi(now,prefs.getLong("wifiRepairAt",0))){
                prefs.edit().putLong("wifiRepairAt",now).apply();
                links.repairWifi();
            }
        }
        publishRetry();
    }
    private synchronized void failedPoll(PC pc,String view,ConnectionLog.Poll trace,Exception failure){
        if(closed||!view.equals(viewId)||list.get(pc.id)!=pc)return;
        String cause=ConnectionLog.cause(failure,trace==null?0:trace.http);
        boolean transientFailure=Arrays.asList("route","timeout","reset","io").contains(cause)
            &&failure instanceof IOException&&(trace==null||trace.http==0);
        try{
            sink.send("state",pc.fields(new JSONObject().put("error","连接失败，请检查同一局域网下的电脑服务。")
                .put("transient",transientFailure).put("fault",cause)));
        }catch(Exception ignored){}
        recordFailure(pc,Reconnect.unreachable(trace,failure));
    }
    synchronized String first(){return list.isEmpty()?"":list.values().iterator().next().addr;}
    synchronized PC get(String id){return list.get(id);}
    synchronized boolean ready(){return !list.isEmpty();}
    synchronized String defaultPeer(){
        String id=prefs.getString("defaultPeer","");
        return list.containsKey(id)?id:"";
    }
    synchronized boolean setDefaultPeer(String id){
        if(id==null||(!id.isEmpty()&&!list.containsKey(id)))return false;
        prefs.edit().putString("defaultPeer",id).apply();
        return true;
    }
    synchronized void remove(String id){
        PC pc=list.remove(id);
        if(pc!=null){
            away(pc,viewId);
            links.forget(id);
            retry.discardPartial();
            if(list.isEmpty()&&retry.connected())publishRetry();
            SharedPreferences.Editor edit=prefs.edit().remove("pcVersion:"+id);
            if(id.equals(prefs.getString("defaultPeer","")))edit.remove("defaultPeer");
            edit.apply();
            try{persist();}catch(Exception ignored){}
        }
    }
    synchronized void rename(String id,String label){
        if(label==null||label.trim().isEmpty()||label.length()>24||label.matches(".*[\\p{C}].*"))return;
        PC pc=list.get(id);
        if(pc!=null){pc.name=label.trim();try{persist();}catch(Exception ignored){}}
    }
    private void issue(String event,PC pc,String route,String message){
        if(closed)return;
        try{
            JSONObject out=new JSONObject().put("error",message);
            if(route!=null)out.put("route",route);
            if(pc!=null){
                if(get(pc.id)!=pc)return;
                pc.fields(out);
            }
            sink.send(event,out);
        }catch(Exception ignored){}
    }
    void probe(String ip){
        if(closed||!enrolling.compareAndSet(false,true))return;
        proposal=null;
        pool.execute(()->{
            try{
                if(!local(ip))throw new IOException();
                Capture capture=new Capture();
                try(Socket raw=new Socket(Proxy.NO_PROXY)){
                    raw.connect(new InetSocketAddress(ip,18765),3300);raw.setSoTimeout(4000);
                    try(SSLSocket s=(SSLSocket)tls(capture).createSocket(raw,ip,18765,false)){
                        s.startHandshake();throw new IOException();
                    }catch(SSLException expected){if(capture.leaf==null)throw expected;}
                }
                capture.leaf.checkValidity();
                Candidate next=new Candidate(ip,capture.leaf);
                PC known=get(next.fp);
                boolean previous=known!=null;
                proposal=next;
                sink.send("probe",new JSONObject().put("addr",ip).put("challenge",next.key)
                    .put("fingerprint",next.fp).put("known",previous).put("label",known==null?"":known.name));
            }catch(Exception e){issue("probe",null,null,"未取得电脑证书，请检查局域网地址和服务。");}
            finally{enrolling.set(false);}
        });
    }
    void pair(String challenge,String code){
        if(closed||!enrolling.compareAndSet(false,true))return;
        pool.execute(()->{
            Candidate c=proposal;
            try{
                if(c==null||!c.key.equals(challenge)||!code.matches("[0-9]{8}")||SystemClock.elapsedRealtime()-c.since>300000){
                    issue("pair",null,null,"核对已过期，请重新检查地址。");return;
                }
                JSONObject data=perform(c.addr,tls(new Pin(c.cert)),c.cert,"pair",new JSONObject().put("code",code),null);
                if(data.has("error")){sink.send("pair",data);return;}
                PC old=get(c.fp);
                String name=old!=null?old.name:data.optString("computer","电脑");
                PC pc=new PC(c.addr,c.cert,data.getString("token"),name,data.optString("platform","电脑"));
                synchronized(this){
                    if(closed)return;
                    list.put(pc.id,pc);persist();links.attach(pc.id);
                    if(retry.connected())publishRetry();
                }
                proposal=null;
                sink.send("pair",pc.fields(new JSONObject()));
            }catch(Exception e){issue("pair",null,null,"配对失败，请重新核对电脑指纹和地址。");}
            finally{enrolling.set(false);}
        });
    }
    static JSONObject perform(String ip,SSLSocketFactory factory,X509Certificate cert,String path,JSONObject data,String token) throws Exception {
        return perform(ip,factory,cert,path,data,token,null);
    }
    private static JSONObject perform(String ip,SSLSocketFactory factory,X509Certificate cert,String path,JSONObject data,String token,ConnectionLog.Poll trace) throws Exception {
        if(!local(ip))throw new IOException();
        HttpsURLConnection c=(HttpsURLConnection)new URL("https://"+ip+":18765/"+path).openConnection(Proxy.NO_PROXY);
        try{
            c.setSSLSocketFactory(factory);
            c.setHostnameVerifier((name,s)->{
                try{return ip.equals(name)&&Arrays.equals(cert.getEncoded(),s.getPeerCertificates()[0].getEncoded());}
                catch(Exception e){return false;}
            });
            c.setInstanceFollowRedirects(false);c.setConnectTimeout(3200);c.setReadTimeout(5800);
            c.setRequestMethod("POST");c.setDoOutput(true);c.setUseCaches(false);
            c.setRequestProperty("Content-Type","application/json");
            if(token!=null)c.setRequestProperty("Authorization","Bearer "+token);
            byte[] content=data.toString().getBytes("UTF-8");
            c.setFixedLengthStreamingMode(content.length);
            try(OutputStream out=c.getOutputStream()){
                if(trace!=null)trace.step="write";
                out.write(content);
            }
            if(trace!=null)trace.step="read";
            int code=c.getResponseCode();
            if(trace!=null)trace.http=code;
            if(code==401)return new JSONObject().put("error","需要重新配对").put("pair",true);
            if(trace!=null)trace.step="body";
            try(InputStream in=code==200?c.getInputStream():c.getErrorStream()){
                ByteArrayOutputStream buf=new ByteArrayOutputStream();byte[] b=new byte[4096];int n;
                while((n=in.read(b))!=-1){buf.write(b,0,n);if(buf.size()>2097152)throw new IOException();}
                if(trace!=null)trace.step="decode";
                JSONObject result=new JSONObject(buf.toString("UTF-8"));
                if(code!=200&&!result.has("error"))throw new IOException();
                return result;
            }
        }finally{c.disconnect();}
    }
    synchronized void foreground(){
        if(!closed&&viewId.isEmpty())viewId=UUID.randomUUID().toString().replace("-","");
    }
    private void away(PC pc,String previous){
        if(closed||previous.isEmpty())return;
        pool.execute(()->{
            try{perform(pc.addr,pc.factory,pc.cert,"away",new JSONObject().put("viewId",previous),pc.token);}
            catch(Exception ignored){} // The short lease also covers abrupt disconnects and older companions.
        });
    }
    synchronized void background(){
        String previous=viewId;viewId="";
        retry.discardPartial();
        for(PC pc:list.values())away(pc,previous);
    }
    synchronized void poll(JSONObject cursors){
        String view=viewId;
        if(closed||view.isEmpty())return;
        boolean activeOnly=cursors!=null&&cursors.optBoolean("activeOnly");
        for(PC pc:list.values())if(retry.canPoll(pc.id)&&pc.polling.compareAndSet(false,true)){
            JSONArray cursor=cursors==null?null:cursors.optJSONArray(pc.id);
            ConnectionLog log=links.attach(pc.id);
            pool.execute(()->{
                ConnectionLog.Poll trace=null;
                try{
                    JSONObject body=new JSONObject().put("version",clientVersion).put("viewId",view);
                    if(activeOnly)body.put("activeOnly",true);
                    if(cursor!=null&&cursor.length()==2&&cursor.optLong(0,0)>0&&
                       cursor.optString(1,"?").matches("([a-f0-9]{24})?"))
                        body.put("historyAfter",new JSONArray().put(cursor.getLong(0)).put(cursor.getString(1)));
                    trace=log.begin(body,SystemClock.elapsedRealtime());
                    JSONObject data=perform(pc.addr,pc.factory,pc.cert,"state",body,pc.token,trace);
                    // A busy Codex database can temporarily return 503 on an authenticated link.
                    // A failed poll must never refresh a lease or leave a decision actionable.
                    if(trace.http==503&&data.has("error"))data.put("transient",true);
                    data.put("refreshMs",SystemClock.elapsedRealtime()-trace.began);
                    log.finish(trace,data,null,SystemClock.elapsedRealtime());
                    if(data.has("error"))data.put("fault",log.lastResult());
                    trace=null;
                    data.remove("linkAck");
                    if(acceptState(pc,view,data))sink.send("state",pc.fields(data));
                }catch(Exception e){
                    log.finish(trace,null,e,SystemClock.elapsedRealtime());
                    failedPoll(pc,view,trace,e);
                }
                finally{pc.polling.set(false);}
            });
        }
    }
    static String[] split(String route){
        return route!=null&&route.matches("[a-f0-9]{64}:[a-f0-9]{32}")?route.split(":",2):null;
    }
    synchronized void respond(String type,String route,String value){
        String[] parts=split(route);
        PC pc=parts==null?null:get(parts[0]);
        if(closed||pc==null){issue(type,null,route,"这台电脑已移除");return;}
        sending.incrementAndGet();
        pool.execute(()->{
            try{
                JSONObject payload=new JSONObject().put("id",parts[1]);
                if(type.equals("answer"))payload.put("answers",new JSONArray(value));
                else if(type.equals("decision"))payload.put("choice",value);
                else throw new IOException();
                if(closed||get(pc.id)!=pc)throw new IOException();
                JSONObject data=perform(pc.addr,pc.factory,pc.cert,type,payload,pc.token);
                if(!closed)sink.send(type,pc.fields(data).put("route",route));
            }catch(Exception e){issue(type,null,route,"无法核实送达，请查看原电脑");}
            finally{sending.decrementAndGet();}
        });
    }
    synchronized void shutdown(){closed=true;proposal=null;pool.shutdownNow();}
}
