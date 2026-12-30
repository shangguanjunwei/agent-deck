package local.codex.deck;

import org.json.JSONArray;
import org.json.JSONObject;
import java.net.*;
import java.security.cert.CertificateException;
import javax.net.ssl.SSLHandshakeException;
import java.util.*;

/** Exercise the same per-computer journal and upload code against Android's org.json API. */
public class ConnectionLogTest {
    static String local="";
    static int writes;
    static JSONObject view(ConnectionLog l) throws Exception {return new JSONObject(l.view());}
    static JSONObject good(String ack) throws Exception {
        return new JSONObject().put("now",1).put("items",new JSONArray()).put("linkAck",ack);
    }
    static JSONObject next(ConnectionLog l,long time,boolean ack) throws Exception {
        JSONObject body=new JSONObject().put("version",14);
        ConnectionLog.Poll p=l.begin(body,time);
        assert body.toString().getBytes("UTF-8").length<1024;
        assert body.getString("rid").matches("[a-f0-9]{16}");
        p.http=200;p.step="decode";
        l.finish(p,good(ack?p.rid:"wrong"),null,time+17);
        return body;
    }
    public static void main(String[] args) throws Exception {
        ConnectionLog.Store persist=x->{local=x;writes++;};
        ConnectionLog a=new ConnectionLog(persist,"","wifi");
        ConnectionLog b=new ConnectionLog(x->{},"","ethernet");
        a.mark("resume");
        next(a,1000,false);
        assert view(a).getInt("pending")==3;
        assert next(a,3500,true).getJSONArray("diag").length()==3;
        assert view(a).getInt("pending")==0;
        int before=writes;
        next(a,6000,true);next(a,8500,true);
        assert writes==before;
        assert a.sessionCounts().equals("0/0/0/0");
        assert new ConnectionLog(x->{} ,local,"wifi").sessionCounts().equals(a.sessionCounts());
        ConnectionLog compact=new ConnectionLog(x->{},"","wifi");
        ConnectionLog.Poll cp=compact.begin(new JSONObject().put("version",24).put("activeOnly",true),1000);
        cp.http=200;
        compact.finish(cp,good(cp.rid).put("totalSessions",31)
            .put("items",new JSONArray().put(new JSONObject().put("status","run"))),null,1017);
        assert compact.sessionCounts().equals("1/0/0/31");
        assert compact.lastResult().equals("ok");
        ConnectionLog.Poll busy=compact.begin(new JSONObject(),1800);
        busy.http=503;
        compact.finish(busy,new JSONObject().put("error","busy"),null,1830);
        assert compact.lastResult().equals("unavailable");
        next(compact,3500,true);
        assert compact.lastResult().equals("ok");
        assert compact.sessionCounts().equals("0/0/0/0");
        assert ConnectionLog.cause(new ConnectException("ECONNREFUSED"),0).equals("refused");
        assert ConnectionLog.cause(new NoRouteToHostException(),0).equals("route");
        assert ConnectionLog.cause(new SSLHandshakeException("x").initCause(new CertificateException("secret")),0).equals("certificate");
        assert ConnectionLog.cause(null,401).equals("auth");
        JSONObject body=new JSONObject().put("version",14);
        ConnectionLog.Poll f=a.begin(body,11000);
        a.finish(f,null,new SocketTimeoutException("private-data-not-for-logs"),14200);
        assert a.lastResult().equals("timeout");
        assert !local.contains("private-data-not-for-logs");
        assert local.contains("last_ok") && local.contains("timeout") && local.contains(f.rid);
        assert !b.view().contains(f.rid) && !b.view().contains("timeout");
        for(int i=1;i<=9;i++){
            ConnectionLog.Poll retry=a.begin(new JSONObject(),11000+i*5000);
            a.finish(retry,null,new SocketTimeoutException(),14200+i*5000);
        }
        assert view(a).getInt("pending")==4;
        a.network("none");a.mark("pause");a.mark("screen_off");
        a.network("wifi");a.mark("screen_on");a.mark("resume");
        JSONObject failReport=next(a,90000,true);
        assert failReport.getJSONArray("diag").getJSONObject(1).getString("r").equals(f.rid);
        assert local.contains("stalled") && local.contains("recovered");
        JSONArray log=view(a).getJSONArray("events");
        assert log.getJSONObject(log.length()-1).getInt("a")==10;
        assert log.getJSONObject(log.length()-1).getLong("d")==81500;
        a.close();
        ConnectionLog again=new ConnectionLog(persist,local,"wifi");
        assert again.view().contains(f.rid) && view(again).getInt("pending")>0;
        for(int i=0;i<9;i++)next(again,5000*i,true);
        assert view(again).getInt("pending")==0;
        for(int i=0;i<240;i++)again.network(i%2==0?"mobile":"wifi");
        assert view(again).getInt("pending")==ConnectionLog.OUTBOX;
        assert view(again).getJSONArray("events").length()==ConnectionLog.HISTORY;
        Set<String> ids=new HashSet<>();
        for(int i=0;i<18;i++)assert ids.add(next(again,50000+i*2500,true).getString("rid"));
        assert view(again).getInt("pending")==0;
        ConnectionLog broken=new ConnectionLog(x->{throw new IllegalStateException();},"corrupted","wifi");
        next(broken,5000,true);
        System.out.println("PASS independent routes, persistence, slow/missing acknowledgements, batching, recovery after 10 timeouts, error categories, retention and storage failure");
        if(args.length>0)System.out.println(failReport.toString());
    }
}
