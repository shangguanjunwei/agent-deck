package local.codex.deck;
import org.json.JSONObject;
import java.util.Arrays;
public class LatestEstimateTest {
    static JSONObject sample(long at,double mah) throws Exception {
        return new JSONObject().put("at",at).put("from",15).put("to",65).put("mah",mah);
    }
    static JSONObject measure(JSONObject... records) throws Exception {
        JSONObject result=new JSONObject();
        CapacityMeter.estimate(result,Arrays.asList(records),5000);
        return result;
    }
    public static void main(String[] args) throws Exception {
        JSONObject prev=sample(1000,2400),latest=sample(2000,1400);
        JSONObject r=measure(latest,prev);
        assert !r.getBoolean("stable")&&r.getInt("autoPct")==56&&r.getInt("autoFull")==2800;
        assert r.getLong("autoAt")==2000;
        r=measure(sample(3000,5000),latest,prev);
        assert r.getInt("autoPct")==56&&r.getLong("autoAt")==2000;
        r=measure(sample(4000,1590),latest,prev);
        assert r.getInt("autoPct")==64&&r.getLong("autoAt")==4000;
        r=measure(sample(3000,2300),prev);
        assert r.getBoolean("stable")&&r.getInt("autoPct")==92;
        assert measure().getInt("autoPct")==0&&!measure().has("autoAt");
        System.out.println("PASS latest valid sample, stable and inconsistent records, invalid newer sample, reset");
    }
}
