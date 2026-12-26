package local.codex.deck;
import android.os.BatteryManager;
public class BatteryChecks08 {
    public static void main(String[] args) {
        assert PhoneBattery.percent(17,20)==85;
        assert PhoneBattery.percent(1,3)==33;
        assert PhoneBattery.percent(0,100)==0;
        assert PhoneBattery.percent(100,100)==100;
        assert PhoneBattery.percent(-1,100)==-1;
        assert PhoneBattery.percent(101,100)==-1;
        assert PhoneBattery.percent(59,0)==-1;
        assert PhoneBattery.percent(2147483647,2147483647)==100;
        assert PhoneBattery.chargeStatus(BatteryManager.BATTERY_STATUS_FULL).equals("full");
        assert PhoneBattery.chargeStatus(BatteryManager.BATTERY_STATUS_CHARGING).equals("charging");
        assert PhoneBattery.chargeStatus(BatteryManager.BATTERY_STATUS_NOT_CHARGING).equals("idle");
        assert PhoneBattery.chargeStatus(BatteryManager.BATTERY_STATUS_DISCHARGING).equals("discharging");
        assert PhoneBattery.chargeStatus(-1).equals("unknown");
        assert PhoneBattery.condition(BatteryManager.BATTERY_HEALTH_COLD).equals("cold");
        assert PhoneBattery.condition(BatteryManager.BATTERY_HEALTH_DEAD).equals("dead");
        assert PhoneBattery.condition(BatteryManager.BATTERY_HEALTH_GOOD).equals("good");
        assert PhoneBattery.condition(BatteryManager.BATTERY_HEALTH_OVERHEAT).equals("hot");
        assert PhoneBattery.condition(BatteryManager.BATTERY_HEALTH_OVER_VOLTAGE).equals("voltage");
        assert PhoneBattery.condition(BatteryManager.BATTERY_HEALTH_UNSPECIFIED_FAILURE).equals("failure");
        assert PhoneBattery.condition(BatteryManager.BATTERY_HEALTH_UNKNOWN).equals("unknown");
        assert PhoneBattery.condition(300).equals("unknown");
        assert PhoneBattery.supply(0).equals("battery");
        assert PhoneBattery.supply(-1).equals("unknown");
        assert PhoneBattery.supply(BatteryManager.BATTERY_PLUGGED_AC).equals("ac");
        assert PhoneBattery.supply(BatteryManager.BATTERY_PLUGGED_USB).equals("usb");
        assert PhoneBattery.supply(BatteryManager.BATTERY_PLUGGED_WIRELESS).equals("wireless");
        assert PhoneBattery.supply(BatteryManager.BATTERY_PLUGGED_DOCK).equals("dock");
        assert PhoneBattery.supply(986).equals("external");
        System.out.println("PASS native battery health, level scaling, invalid input, status and power sources");
    }
}
