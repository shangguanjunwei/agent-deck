package local.codex.deck;

import android.content.*;
import android.net.*;
import android.net.wifi.WifiManager;
import android.os.Build;
import java.util.*;

/** Observe changes to the app's default route. No network scanning, SSID, MAC address or location. */
final class LinkMonitor {
    private final Context app;
    private final SharedPreferences prefs;
    private final Map<String,ConnectionLog> logs=new HashMap<>();
    private ConnectivityManager cm;
    private Network current;
    private String transport="unknown";
    private boolean observing,receiver,closed;
    LinkMonitor(Context context){
        app=context.getApplicationContext();
        prefs=app.getSharedPreferences("connection_history",Context.MODE_PRIVATE);
        try{
            cm=app.getSystemService(ConnectivityManager.class);
            current=cm.getActiveNetwork();
            transport=current==null?"none":kind(cm.getNetworkCapabilities(current));
            cm.registerDefaultNetworkCallback(callback);
            observing=true;
        }catch(RuntimeException ignored){transport="unknown";}
        try{
            IntentFilter f=new IntentFilter(Intent.ACTION_SCREEN_OFF);f.addAction(Intent.ACTION_SCREEN_ON);
            if(Build.VERSION.SDK_INT>=33)app.registerReceiver(screen,f,Context.RECEIVER_NOT_EXPORTED);
            else app.registerReceiver(screen,f);
            receiver=true;
        }catch(RuntimeException ignored){}
    }
    private static String kind(NetworkCapabilities nc){
        if(nc==null)return "unknown";
        if(nc.hasTransport(NetworkCapabilities.TRANSPORT_VPN))return "vpn";
        if(nc.hasTransport(NetworkCapabilities.TRANSPORT_WIFI))return "wifi";
        if(nc.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET))return "ethernet";
        if(nc.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR))return "mobile";
        return "other";
    }
    private synchronized void changed(Network path,String next){
        if(closed||(Objects.equals(path,current)&&next.equals(transport)))return;
        current=path;transport=next;
        for(ConnectionLog l:logs.values())l.network(next);
    }
    private final ConnectivityManager.NetworkCallback callback=new ConnectivityManager.NetworkCallback(){
        @Override public void onCapabilitiesChanged(Network path,NetworkCapabilities capabilities){
            changed(path,kind(capabilities));
        }
        @Override public void onLost(Network path){
            synchronized(LinkMonitor.this){
                if(path.equals(current))changed(null,"none");
            }
        }
    };
    private final BroadcastReceiver screen=new BroadcastReceiver(){
        @Override public void onReceive(Context ctx,Intent i){
            if(Intent.ACTION_SCREEN_OFF.equals(i.getAction()))mark("screen_off");
            if(Intent.ACTION_SCREEN_ON.equals(i.getAction()))mark("screen_on");
        }
    };
    synchronized ConnectionLog attach(String peer){
        ConnectionLog log=logs.get(peer);
        if(log==null){
            String old="";
            try{old=prefs.getString(peer,"");}catch(RuntimeException ignored){}
            log=new ConnectionLog(data->prefs.edit().putString(peer,data).apply(),old,transport);
            logs.put(peer,log);
        }
        return log;
    }
    synchronized void mark(String what){
        if(!closed)for(ConnectionLog log:logs.values())log.mark(what);
    }
    synchronized boolean canReassociate(){
        if(closed||Build.VERSION.SDK_INT>=29||!"wifi".equals(transport)||current==null)return false;
        try{return current.equals(cm.getActiveNetwork())&&"wifi".equals(kind(cm.getNetworkCapabilities(current)));}
        catch(RuntimeException ignored){return false;}
    }
    @SuppressWarnings("deprecation")
    synchronized void repairWifi(){
        if(!canReassociate())return;
        boolean accepted=false;
        try{
            WifiManager wifi=app.getSystemService(WifiManager.class);
            accepted=wifi!=null&&wifi.isWifiEnabled()&&wifi.reassociate();
        }catch(RuntimeException ignored){}
        for(ConnectionLog log:logs.values())log.markRepair(accepted);
    }
    synchronized void stale(String peer){
        ConnectionLog l=logs.get(peer);
        if(l!=null&&!closed)l.mark("stale");
    }
    synchronized String view(String peer){
        ConnectionLog l=logs.get(peer);
        return l!=null&&!closed?l.view():"{}";
    }
    synchronized void forget(String peer){
        ConnectionLog l=logs.remove(peer);
        if(l!=null)l.close();
        try{prefs.edit().remove(peer).apply();}catch(RuntimeException ignored){}
    }
    void release(){
        synchronized(this){
            closed=true;
            for(ConnectionLog l:logs.values())l.close();
            logs.clear();
        }
        if(observing)try{cm.unregisterNetworkCallback(callback);}catch(RuntimeException ignored){}
        if(receiver)try{app.unregisterReceiver(screen);}catch(RuntimeException ignored){}
    }
}
