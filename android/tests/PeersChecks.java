package local.codex.deck;
import org.json.JSONArray;
import org.json.JSONObject;
public class PeersChecks {
 public static void main(String[] args) throws Exception {
  String id="ea123456789112345678911234567890";
  String a=Peers.id(new byte[]{1}), b=Peers.id(new byte[]{2});
  assert Peers.local("10.9.8.7") && Peers.local("192.168.0.1") && Peers.local("172.16.1.2");
  assert !Peers.local("8.8.8.8") && !Peers.local("http://127.0.0.1") && !Peers.local("172.32.1.2") && !Peers.local("localhost");
  assert Peers.split(id)==null && Peers.split(b+":"+id)[0].equals(b);
  JSONObject state=new JSONObject().put("items",new JSONArray()).put("now",123).put("version",13);
  assert Peers.reportedVersion(state).isEmpty();
  for(String v:new String[]{"0.13","0.13.1","1.2.3-rc.1+build.2"}){
   assert Peers.reportedVersion(state.put("companionVersion",v)).equals(v);
   assert Peers.reportedVersion(state.put("companionVersion","v"+v)).equals(v);
  }
  for(Object bad:new Object[]{13,"13","",JSONObject.NULL,"v.","1.2\n","0.13<img>","0.1.2.3.4","0.1-"+id})
   assert Peers.reportedVersion(state.put("companionVersion",bad)).isEmpty();
  assert Peers.reportedVersion(state.put("companionVersion","1.0").put("error","offline")).isEmpty();
  state.remove("error");
  state.remove("items");
  assert Peers.reportedVersion(state).isEmpty();
  Main.ApprovalGate g=new Main.ApprovalGate();
  String tok=g.begin(a+":"+id,500);assert !tok.isEmpty();
  assert !g.accept(b+":"+id,tok,1450);
  tok=g.begin(b+":"+id,600);
  assert g.accept(b+":"+id,tok,1500);
  assert !g.accept(b+":"+id,tok,3100);
  assert Main.AlertMode.parse("off")==Main.AlertMode.OFF;
  System.out.println("Companion versions, independent routes, LAN filter and host-bound approval PASS");
 }
}
