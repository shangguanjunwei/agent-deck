package local.codex.deck;

import java.util.Arrays;

/** Pure math for the battery-side, foreground-only capacity estimate. */
final class CapacityMath {
    static final int MIN_POINTS=20, LOW=5, HIGH=95, KEEP=5;
    static final long MAX_STEP_MS=18000;
    static final int MISSING=Integer.MIN_VALUE;

    static boolean validDesign(int value) {return value>=500 && value<=30000;}
    static boolean plausible(double full,int design) {
        return validDesign(design) && Double.isFinite(full) && full>=design*.10 && full<=design*1.30;
    }
    static double capacity(double batteryMah,int from,int to) {
        if(from<0||to>100||to-from<MIN_POINTS||batteryMah<=0||!Double.isFinite(batteryMah))return 0;
        return batteryMah*100.0/(to-from);
    }
    static int health(double full,int design) {
        return plausible(full,design)?(int)Math.round(100.0*full/design):0;
    }
    static double median(double[] measured) {
        if(measured.length==0)return 0;
        double[] copy=measured.clone();
        Arrays.sort(copy);
        int n=copy.length;
        return (copy[(n-1)/2]+copy[n/2])/2;
    }
    static boolean consistent(double[] measured) {
        if(measured.length<=1)return true;
        double center=median(measured);
        int agreeing=0;
        for(double full:measured)if(Math.abs(full-center)<=.12*center)agreeing++;
        return agreeing>measured.length/2;
    }

    static final class Reading {
        final int from,to;
        final double mah,full;
        final long duration;
        Reading(int from,int to,double mah,long duration){
            this.from=from;this.to=to;this.mah=mah;this.duration=duration;
            full=capacity(mah,from,to);
        }
    }

    /**
     * Start at the first observed percentage boundary. A sample is only committed
     * at another boundary, so a partial first or last percent is never projected.
     * Account for signed net current before taking its magnitude. Some phones
     * invert the whole convention. Opposite-direction current must still subtract.
     */
    static final class Window {
        int start=-1,level=-1,raw=MISSING;
        long last=-1,origin;
        private int minReading,maxReading,steps,zeroRun;
        private double signed,throughput;
        boolean stored;
        String state="idle";
        int points(){return start<0?0:level-start;}
        double net(){return Math.abs(signed);}
        void stop(String reason) {
            start=level=-1;last=-1;raw=MISSING;origin=0;
            signed=throughput=0;stored=false;steps=zeroRun=0;state=reason;
        }
        private void seed(int pct,long now,int ua,String reason){
            stop(reason);level=pct;last=now;raw=ua;zeroRun=ua==0?1:0;
        }
        Reading add(int pct,int ua,long now,int design){
            if(!validDesign(design)){stop("design");return null;}
            if(pct<LOW||pct>HIGH){stop(pct<LOW?"low":"high");return null;}
            if(ua==MISSING||Math.abs((long)ua)>20000000L){stop("sensor");return null;}
            if(last<0) {
                seed(pct,now,ua,ua==0?"zero":"anchor");return null;
            }
            long dt=now-last;
            if(dt<0||dt>MAX_STEP_MS||pct<level||pct>level+1) {
                seed(pct,now,ua,"restart");return null;
            }
            if(dt==0 && pct==level)return null;
            // A short zero crossing is possible. A sustained series of zeros
            // cannot support extrapolation, including across a percentage edge.
            zeroRun=ua==0?zeroRun+1:0;
            if(zeroRun>=3 || ("zero".equals(state)&&ua==0)){
                seed(pct,now,ua,"zero");return null;
            }
            if("zero".equals(state)){
                seed(pct,now,ua,"anchor");return null;
            }
            boolean up=pct>level;
            if(start<0) {
                if(up) {
                    start=pct;origin=now;minReading=maxReading=ua;state="sampling";
                }
                last=now;level=pct;raw=ua;return null;
            }
            // µA × milliseconds ÷ 3,600,000,000 gives mAh.
            signed+=((double)raw+ua)*dt/7200000000.0;
            throughput+=(Math.abs((double)raw)+Math.abs((double)ua))*dt/7200000000.0;
            minReading=Math.min(minReading,ua);maxReading=Math.max(maxReading,ua);
            steps++;level=pct;raw=ua;last=now;
            if(!up||points()<MIN_POINTS)return null;
            Reading r=new Reading(start,level,net(),now-origin);
            if(steps<MIN_POINTS||r.duration<120000||minReading==maxReading||
                throughput<=0||r.mah<.7*throughput||!plausible(r.full,design)) {
                state="rejected";return null;
            }
            state="measured";
            return r;
        }
    }
}
