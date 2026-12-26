package local.codex.deck;
public class Alerts06{
 public static void main(String[] args){
  assert Main.AlertMode.parse(null)==Main.AlertMode.BOTH;
  assert Main.AlertMode.parse("both").audio&&Main.AlertMode.parse("both").haptic;
  assert Main.AlertMode.parse("sound").audio&&!Main.AlertMode.parse("sound").haptic;
  assert !Main.AlertMode.parse("vibrate").audio&&Main.AlertMode.parse("vibrate").haptic;
  assert Main.gain(100)==1f&&Main.gain(0)==0f&&Main.gain(35)==.35f;
  assert Main.gain(-1)==0f&&Main.gain(101)==1f;
  System.out.println("Native alert modes and gain PASS");
 }
}
