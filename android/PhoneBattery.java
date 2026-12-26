package local.codex.deck;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.os.BatteryManager;
import android.os.Build;
import org.json.JSONException;
import org.json.JSONObject;

/** Receives only the phone's protected system battery broadcast while the panel is in front. */
final class PhoneBattery extends BroadcastReceiver {
    interface Sink { void updated(JSONObject reading); }
    private final Sink sink;
    private boolean listening;
    private CapacityMeter meter;
    void setMeter(CapacityMeter value){meter=value;}
    private volatile boolean subscribed;
    private volatile JSONObject last = new JSONObject();

    PhoneBattery(Sink sink) { this.sink=sink; }

    void resume(Context context) {
        if(listening)return;
        IntentFilter filter=new IntentFilter(Intent.ACTION_BATTERY_CHANGED);
        try {
            Intent sticky=Build.VERSION.SDK_INT>=33
                ? context.registerReceiver(this,filter,Context.RECEIVER_NOT_EXPORTED)
                : context.registerReceiver(this,filter);
            listening=true;
            if(sticky!=null)onReceive(context,sticky);
        } catch (SecurityException | IllegalArgumentException unavailable) {
            publish(new JSONObject());
        }
    }

    void pause(Context context) {
        if(meter!=null)meter.leave();
        if(!listening)return;
        listening=false;
        context.unregisterReceiver(this);
    }

    String subscribe() {
        // The sticky broadcast can arrive before the WebView has installed its event handlers.
        subscribed=true;
        return last.toString();
    }

    static int percent(int level,int scale) {
        if(scale<=0 || level<0 || level>scale)return -1;
        return (int)Math.round(100.0*level/scale);
    }

    static String condition(int code) {
        switch(code) {
            case BatteryManager.BATTERY_HEALTH_GOOD:return "good";
            case BatteryManager.BATTERY_HEALTH_COLD:return "cold";
            case BatteryManager.BATTERY_HEALTH_OVERHEAT:return "hot";
            case BatteryManager.BATTERY_HEALTH_DEAD:return "dead";
            case BatteryManager.BATTERY_HEALTH_OVER_VOLTAGE:return "voltage";
            case BatteryManager.BATTERY_HEALTH_UNSPECIFIED_FAILURE:return "failure";
            default:return "unknown";
        }
    }

    static String chargeStatus(int code) {
        switch(code) {
            case BatteryManager.BATTERY_STATUS_CHARGING:return "charging";
            case BatteryManager.BATTERY_STATUS_FULL:return "full";
            case BatteryManager.BATTERY_STATUS_NOT_CHARGING:return "idle";
            case BatteryManager.BATTERY_STATUS_DISCHARGING:return "discharging";
            default:return "unknown";
        }
    }

    static String supply(int code) {
        switch(code) {
            case 0:return "battery";
            case BatteryManager.BATTERY_PLUGGED_AC:return "ac";
            case BatteryManager.BATTERY_PLUGGED_USB:return "usb";
            case BatteryManager.BATTERY_PLUGGED_WIRELESS:return "wireless";
            case BatteryManager.BATTERY_PLUGGED_DOCK:return "dock";
            default:return code>0?"external":"unknown";
        }
    }

    @Override public void onReceive(Context context,Intent intent) {
        if(!listening || intent==null || !Intent.ACTION_BATTERY_CHANGED.equals(intent.getAction()))return;
        JSONObject reading=new JSONObject();
        try {
            boolean present=intent.getBooleanExtra(BatteryManager.EXTRA_PRESENT,true);
            reading.put("present",present);
            if(present) {
                int pct=percent(intent.getIntExtra(BatteryManager.EXTRA_LEVEL,-1),
                                intent.getIntExtra(BatteryManager.EXTRA_SCALE,-1));
                if(pct>=0)reading.put("level",pct);
                // EXTRA_HEALTH is categorical. Neither remaining charge nor full-charge
                // fields identify the cell's capacity retention on this device.
                reading.put("health",condition(intent.getIntExtra(BatteryManager.EXTRA_HEALTH,0)));
                reading.put("status",chargeStatus(intent.getIntExtra(BatteryManager.EXTRA_STATUS,0)));
                reading.put("supply",supply(intent.getIntExtra(BatteryManager.EXTRA_PLUGGED,-1)));
                int tenths=intent.getIntExtra(BatteryManager.EXTRA_TEMPERATURE,Integer.MIN_VALUE);
                if(tenths>=-1000 && tenths<=2000)reading.put("tenths",tenths);
                int mv=intent.getIntExtra(BatteryManager.EXTRA_VOLTAGE,0);
                if(mv>0 && mv<100000)reading.put("mv",mv);
                if(Build.VERSION.SDK_INT>=34) {
                    int count=intent.getIntExtra(BatteryManager.EXTRA_CYCLE_COUNT,-1);
                    if(count>=0)reading.put("cycles",count);
                }
            }
        } catch(JSONException | ClassCastException invalid) {
            reading=new JSONObject();
        }
        publish(reading);
    }

    private void publish(JSONObject reading) {
        if(meter!=null)meter.power(reading);
        if(last.toString().equals(reading.toString()))return;
        last=reading;
        if(subscribed)sink.updated(reading);
    }

    String diagnostic() {
        JSONObject r=last;
        return " battery="+r.optInt("level",-1)+" health="+r.optString("health","unknown")+
            " charge="+r.optString("status","unknown")+" supply="+r.optString("supply","unknown")+
            " tenths="+r.optInt("tenths",Integer.MIN_VALUE)+" mv="+r.optInt("mv",-1)+
            " batteryUI="+subscribed;
    }
}
