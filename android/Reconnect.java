package local.codex.deck;

import java.util.HashSet;
import java.util.Set;
import org.json.JSONObject;

/** Counts completed rounds across all paired computers, not individual timers or packets. */
final class Reconnect {
    static final int INITIAL=30, EXTRA=100;
    static final long WIFI_COOLDOWN=15*60*1000L;
    private final Set<String> failed=new HashSet<>();
    private int rounds, limit=INITIAL, networkRounds;
    private boolean paused, wifiTried, routeFailure=true;

    Reconnect(String saved){
        if(saved.isEmpty())return;
        try{
            JSONObject data=new JSONObject(saved);
            limit=data.optInt("limit")==EXTRA?EXTRA:INITIAL;
            rounds=Math.max(0,Math.min(limit,data.optInt("rounds")));
            paused=rounds==limit&&data.optBoolean("paused");
            wifiTried=data.optBoolean("wifiTried");
        }catch(Exception ignored){}
    }
    JSONObject snapshot(){
        try{
            return new JSONObject().put("rounds",rounds).put("limit",limit)
                .put("paused",paused).put("wifiTried",wifiTried);
        }catch(Exception impossible){throw new IllegalStateException(impossible);}
    }
    boolean stopped(){return rounds>=limit;}
    boolean canPoll(String id){return !stopped()&&!failed.contains(id);}
    void discardPartial(){
        failed.clear();
        routeFailure=true;
    }
    boolean failed(String id,int peerCount,boolean unreachable){
        if(stopped()||!failed.add(id))return false;
        routeFailure&=unreachable;
        if(failed.size()<peerCount)return false;
        rounds++;
        networkRounds=routeFailure?networkRounds+1:0;
        discardPartial();
        return true;
    }
    boolean connected(){
        discardPartial();
        networkRounds=0;
        boolean changed=rounds!=0||limit!=INITIAL||wifiTried;
        rounds=0;
        limit=INITIAL;
        paused=false;
        wifiTried=false;
        return changed;
    }
    boolean choose(boolean resume){
        if(!stopped()||paused&&!resume)return false;
        paused=!resume;
        if(resume){
            limit=EXTRA;
            rounds=0;
            networkRounds=0;
        }
        return true;
    }
    // One reassociation per outage, even when the user grants more retry rounds.
    boolean allowWifi(long now,long previous){
        if(stopped()||wifiTried||networkRounds<6||now-previous<WIFI_COOLDOWN)return false;
        wifiTried=true;
        return true;
    }
    static boolean unreachable(ConnectionLog.Poll poll,Throwable failure){
        if(poll==null||poll.http!=0||!"connect".equals(poll.step)||failure==null)return false;
        String reason=ConnectionLog.cause(failure,poll.http);
        return "route".equals(reason)||"timeout".equals(reason)||
            ("io".equals(reason)&&failure instanceof java.net.ConnectException);
    }
}
