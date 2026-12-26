package local.codex.deck;

import android.content.Context;
import android.content.SharedPreferences;
import android.os.BatteryManager;
import android.os.Build;
import android.os.SystemClock;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.ScheduledThreadPoolExecutor;
import java.util.concurrent.TimeUnit;

/** Local estimates only. No histories or battery values are sent to the desktop. */
final class CapacityMeter {
    interface Sink {void changed(JSONObject state);}
    private final Sink sink;
    private final SharedPreferences prefs;
    private final BatteryManager manager;
    private final ScheduledThreadPoolExecutor worker=new ScheduledThreadPoolExecutor(1);
    private ScheduledFuture<?> task;
    private final CapacityMath.Window window=new CapacityMath.Window();
    private final ArrayList<JSONObject> samples=new ArrayList<>();
    private final int factory;
    private int design,manualMah,manualFrom,manualTo,pct=-1;
    private boolean manual,paused,charging,closed,subscribed;
    private String source="";
    private long generation,revision,pollCount;
    private final int NONE=CapacityMath.MISSING;

    CapacityMeter(Context ctx,Sink callback){
        sink=callback;
        Context app=ctx.getApplicationContext();
        prefs=app.getSharedPreferences("capacity_v1",Context.MODE_PRIVATE);
        manager=app.getSystemService(BatteryManager.class);
        worker.setRemoveOnCancelPolicy(true);
        factory="V1934A".equalsIgnoreCase(Build.MODEL)?5000:0;
        design=prefs.getInt("design",factory);
        if(!CapacityMath.validDesign(design))design=factory;
        manualMah=prefs.getInt("mah",0);
        manualFrom=prefs.getInt("from",-1);
        manualTo=prefs.getInt("to",-1);
        manual=prefs.getBoolean("manual",false)&&CapacityMath.plausible(manualCapacity(),design);
        paused=prefs.getBoolean("paused",false);
        try{
            JSONArray past=new JSONArray(prefs.getString("samples","[]"));
            for(int i=0;i<past.length()&&samples.size()<CapacityMath.KEEP;i++){
                JSONObject v=past.optJSONObject(i);
                if(v==null)continue;
                int lo=v.optInt("from",-1),hi=v.optInt("to",-1);
                double full=CapacityMath.capacity(v.optDouble("mah",0),lo,hi);
                if(lo>=CapacityMath.LOW&&hi<=CapacityMath.HIGH&&v.optLong("at",0)>0&&full>0&&full<=39000)samples.add(v);
            }
        }catch(JSONException ignored){}
    }
    private double manualCapacity(){
        return manualFrom<0?manualMah:CapacityMath.capacity(manualMah,manualFrom,manualTo);
    }
    private void resetRecords(){
        samples.clear();manual=false;manualMah=0;manualFrom=manualTo=-1;
    }
    private void save(){
        prefs.edit().putInt("design",design).putBoolean("paused",paused).putBoolean("manual",manual)
            .putInt("mah",manualMah).putInt("from",manualFrom).putInt("to",manualTo)
            .putString("samples",new JSONArray(samples).toString()).apply();
    }
    private void halt(String reason){
        generation++;
        if(task!=null){task.cancel(false);task=null;}
        window.stop(reason);
    }
    private void schedule(boolean immediate){
        String stop=manual?"manual":paused?"paused":!CapacityMath.validDesign(design)?"design":
            !charging||pct<0?"idle":pct<CapacityMath.LOW?"low":pct>CapacityMath.HIGH?"high":
            manager==null?"sensor":null;
        int latest=CapacityMath.HIGH-CapacityMath.MIN_POINTS;
        if(stop==null&&window.start<0&&(pct>latest||pct==latest&&window.level!=latest-1))stop="high";
        if(stop!=null){halt(stop);return;}
        if(task!=null&&!immediate)return;
        if(task!=null)task.cancel(false);
        final long key=++generation;
        if(!closed)task=worker.scheduleWithFixedDelay(()->poll(key),0,5,TimeUnit.SECONDS);
    }
    synchronized void power(JSONObject battery){
        if(closed)return;
        boolean active=battery.optBoolean("present",true)&&"charging".equals(battery.optString("status"));
        int level=battery.optInt("level",-1);
        String supply=battery.optString("supply","");
        if(active==charging&&pct==level&&source.equals(supply))return;
        if(!source.equals(supply))halt("idle");
        charging=active;source=supply;pct=level;
        schedule(true);
        notifyView();
    }
    synchronized void leave(){
        charging=false;pct=-1;source="";halt("idle");
    }
    synchronized void close(){
        closed=true;leave();worker.shutdownNow();
    }
    private void poll(long key){
        int ua=NONE;
        try{ua=manager.getIntProperty(BatteryManager.BATTERY_PROPERTY_CURRENT_NOW);}
        catch(RuntimeException unavailable){}
        synchronized(this){
            if(closed||key!=generation)return;
            pollCount++;
            CapacityMath.Reading r=window.add(pct,ua,SystemClock.elapsedRealtime(),design);
            if(r!=null){
                try{
                    JSONObject v=new JSONObject().put("at",System.currentTimeMillis())
                        .put("from",r.from).put("to",r.to).put("mah",r.mah).put("ms",r.duration);
                    // A longer reading from this same charge replaces its shorter prefix.
                    if(window.stored&&!samples.isEmpty())samples.set(0,v);
                    else {samples.add(0,v);window.stored=true;}
                    while(samples.size()>CapacityMath.KEEP)samples.remove(samples.size()-1);
                    save();
                }catch(JSONException invalid){}
            }
            if(pct==CapacityMath.HIGH&&task!=null){task.cancel(false);task=null;}
            notifyView();
        }
    }
    static void estimate(JSONObject result,java.util.List<JSONObject> samples,int design) throws JSONException {
        double[] all=new double[samples.size()];int n=0;
        for(JSONObject v:samples){
            double full=CapacityMath.capacity(v.optDouble("mah",0),v.optInt("from",-1),v.optInt("to",-1));
            if(CapacityMath.plausible(full,design)){
                // Samples are stored newest first, including across restarts and design edits.
                if(n==0)result.put("autoAt",v.getLong("at"));
                all[n++]=full;
            }
        }
        double latest=n==0?0:all[0];
        result.put("count",n).put("stable",CapacityMath.consistent(Arrays.copyOf(all,n)))
            .put("autoFull",Math.round(latest)).put("autoPct",CapacityMath.health(latest,design));
    }
    private void notifyView(){
        revision++;if(subscribed)sink.changed(state());
    }
    synchronized String subscribe(){subscribed=true;return state().toString();}
    synchronized JSONObject state(){
        JSONObject o=new JSONObject();
        try{
            estimate(o,samples,design);
            double own=manualCapacity();
            o.put("revision",revision).put("factory",factory).put("design",design)
                .put("manual",manual).put("paused",paused).put("status",window.state)
                .put("span",CapacityMath.MIN_POINTS).put("high",CapacityMath.HIGH)
                .put("from",window.start).put("level",pct).put("points",window.points())
                .put("net",Math.round(window.net())).put("records",new JSONArray(samples))
                .put("manualFull",Math.round(own)).put("manualPct",CapacityMath.health(own,design))
                .put("input",manualMah).put("inputFrom",manualFrom).put("inputTo",manualTo);
            if(window.raw!=NONE)o.put("amps",Math.round(Math.abs((double)window.raw)/1000));
        }catch(JSONException ignored){}
        return o;
    }
    /** Only named local settings cross the WebView bridge. Invalid drafts never replace a result. */
    synchronized String edit(String kind,int n,int a,int b){
        if(closed||kind==null)return "";
        switch(kind){
            case "design":
                if(!CapacityMath.validDesign(n))return "";
                if(design==n)return state().toString();
                design=n;
                if(!CapacityMath.plausible(manualCapacity(),design))manual=false;
                break;
            case "full":
            case "segment":
                boolean segment="segment".equals(kind);
                if(n<1||n>39000||!CapacityMath.plausible(segment?CapacityMath.capacity(n,a,b):n,design))return "";
                manualMah=n;manualFrom=segment?a:-1;manualTo=segment?b:-1;manual=true;break;
            case "auto":
                if(!CapacityMath.validDesign(design))return "";
                paused=false;manual=false;break;
            case "pause":paused=true;manual=false;break;
            case "restart":
                if(!CapacityMath.validDesign(n))return "";
                design=n;paused=false;
                // Use the same atomic local update for a new cell and cleared data.
                resetRecords();break;
            case "clear":resetRecords();break;
            default:return "";
        }
        halt("idle");save();schedule(true);
        revision++;return state().toString();
    }
    synchronized String diagnostic(){
        JSONObject current=state();
        return " designMah="+design+" capacityMode="+(manual?"manual":paused?"paused":"auto")+
            " sampleStatus="+window.state+" currentUA="+(window.raw==NONE?"na":window.raw)+
            " meterUI="+subscribed+" currentSamples="+pollCount+
            " span="+window.points()+" records="+samples.size()+" healthEstimate="+
            current.optInt(manual?"manualPct":"autoPct",0)+" estimateStable="+current.optBoolean("stable")+
            " measuredAt="+current.optLong("autoAt",0)+" estimatedMah="+current.optLong(manual?"manualFull":"autoFull",0);
    }
}
