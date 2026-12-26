package local.codex.deck;
import java.util.Arrays;
import static local.codex.deck.CapacityMath.*;
public class CapacityMathTest {
  static void near(double a,double b){assert Math.abs(a-b)<1e-6:a+" != "+b;}
  static int current(int i,int flavor){
    int normal=(i&1)==0?801000:799000;
    switch(flavor){
      case 1:return -normal;
      case 2:return 800000;
      case 3:return 0;
      case 4:return (i&1)==0?799000:-801000;
      case 5:return (i&1)==0?900000:-100000;
      case 6:return normal*2;
      case 7:return i%10==1?0:normal;
      default:return normal;
    }
  }
  static Window run(int start,int points,int flavor,int perStep,long delta){
    Window w=new Window();
    assert w.add(start-1,1220000,0,5000)==null;
    assert w.add(start-1,1290000,4000,5000)==null;
    assert w.add(start,current(0,flavor),9100,5000)==null;
    for(int i=1;i<=points*perStep;i++){
      Reading r=w.add(start+i/perStep,current(i,flavor),9100+i*delta,5000);
      if(i%perStep!=0||i/perStep<20||flavor>=2&&flavor!=5&&flavor!=7||perStep*delta*20<120000){
        assert r==null:"Unexpected reading at sample "+i;continue;
      }
      assert r!=null : "Missing reading "+w.state+" at "+i;
      assert r.duration==delta*i && r.from==start && r.to==start+i/perStep;
      if(flavor!=7){
        near(r.mah,(flavor==5?400:800)*r.duration/3600000.);
        near(r.full,(flavor==5?2000:4000));
        assert health(r.full,5000)==(flavor==5?40:80);
      }
    }
    return w;
  }
  public static void main(String[] args){
    assert validDesign(500)&&validDesign(30000)&&!validDesign(499)&&!validDesign(30001);
    assert !plausible(0,0)&&!plausible(Double.NaN,5000)&&!plausible(Double.POSITIVE_INFINITY,5000);
    assert health(5200,5000)==104&&health(6500,5000)==130&&health(6501,5000)==0;
    assert health(499,5000)==0&&health(500,5000)==10;
    near(capacity(2580,20,80),4300);assert health(capacity(2580,20,80),5000)==86;
    near(capacity(800,50,70),4000);near(capacity(3975,0,100),3975);
    for(double y:new double[]{capacity(2,-1,50),capacity(2000,1,101),capacity(2000,50,69),
      capacity(0,0,22),capacity(3000,60,50),capacity(Double.NaN,0,100),capacity(Double.POSITIVE_INFINITY,0,100)})near(y,0);
    double[] a={4200,4100,4300,4150,6000},original=a.clone();
    near(median(a),4200);assert Arrays.equals(original,a);
    near(median(new double[]{4000,4200}),4100);near(median(new double[0]),0);
    assert consistent(a)&&consistent(new double[]{4000})&&consistent(new double[]{3950,4100});
    assert !consistent(new double[]{2200,5500})&&!consistent(new double[]{1800,3500,5500});
    System.out.println("PASS manual full & segment, 20→80% and 2580 mAh = 4300 mAh, 86%; bounds, median and disagreement");
    for(int f=0;f<=7;f++){
      Window w=run(21,23,f,36,5000);
      if(f==3)assert w.state.equals("zero")&&w.start<0;
      else if(f==0||f==1||f==5||f==7)assert w.state.equals("measured");
      else assert w.state.equals("rejected");
    }
    assert run(75,20,0,36,5000).points()==20;
    assert run(21,19,0,36,5000).state.equals("sampling");
    assert run(21,20,0,1,5000).state.equals("rejected");
    System.out.println("PASS known signed current, reverse polarity, short zero crossings, long zeros, unstable, unsupported and high/low signals");
    Window w=run(9,20,0,36,5000);
    long t=w.last; int end=w.level;
    assert w.add(end,800000,t+5000,5000)==null;assert w.points()==20;
    assert w.add(end,800000,t+5001+MAX_STEP_MS,5000)==null;
    assert w.state.equals("restart")&&w.start==-1&&w.net()==0&&!w.stored;
    t=w.last;w.add(end+1,800000,t+100,5000);assert w.start==end+1;
    w.add(end+3,800000,t+150,5000);assert w.start<0;
    w.add(end+4,800000,t+200,5000);assert w.start>=0;
    w.add(end+3,800000,t+220,5000);assert w.start<0;
    w.add(50,MISSING,t+250,5000);assert w.state.equals("sensor");
    w.add(51,20000001,t+300,5000);assert w.state.equals("sensor");
    w.add(4,150000,t+400,5000);assert w.state.equals("low");
    w.add(96,150000,t+480,5000);assert w.state.equals("high");
    w.add(55,150000,t+520,0);assert w.state.equals("design");
    w=run(21,10,1,36,5000);
    for(int i=0;i<3;i++)w.add(w.level,0,w.last+5000,5000);
    assert w.start<0&&w.state.equals("zero")&&w.net()==0;
    w.add(32,800000,w.last+5000,5000);assert w.start<0&&w.state.equals("anchor");
    System.out.println("PASS first/last partial edges, gap, jump, reversal, 74→75→95, zero recovery, short-duration rejection");
  }
}
