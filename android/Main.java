package local.codex.deck;
import android.app.*;
import android.content.*;
import android.os.*;
import android.view.*;
import android.webkit.*;
import android.widget.Toast;
import android.database.Cursor;
import android.media.*;
import android.net.Uri;
import android.provider.MediaStore;
import android.provider.OpenableColumns;
import org.json.JSONArray;
import java.io.*;
import org.json.JSONObject;
import java.util.concurrent.*;

public class Main extends Activity {
    private Peers peers;
    private String phoneVersion;
    private LinkMonitor links;
    private CapacityMeter capacityMeter;
    private WebView web;
    private KeyboardLayout keyboardLayout;
    private volatile boolean visible=false;
    private final ApprovalGate approval=new ApprovalGate();
    private final PhoneBattery phoneBattery=new PhoneBattery(reading->reply("battery",reading));
    private SharedPreferences prefs,completed;
    private volatile int onlinePCs,runningSessions,pendingActions,passiveNotices;
    private volatile int dashboardScope,dashboardCards,trendTiles,trendSamples;
    private final Handler main=new Handler(Looper.getMainLooper());
    private final ExecutorService sounds=Executors.newSingleThreadExecutor();
    private final ConcurrentMap<String,String> tones=new ConcurrentHashMap<>();
    private final AudioAttributes notification=new AudioAttributes.Builder()
        .setUsage(AudioAttributes.USAGE_NOTIFICATION_EVENT)
        .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build();
    private MediaPlayer player;
    private volatile int alertVolume=100,finishVolume=100;
    private boolean playingFinish;
    private int completions, answersSent, answersDelivered, questionAlerts;
    private volatile int pendingFinishes;
    private int immersiveFlags;
    private volatile String screen="starting";
    private int alerts=0, plays=0, vibrations=0;
    private static final int PICK_AUDIO=22,PICK_FINISH=23;
    private static final Uri BUILT_IN=MediaStore.Audio.Media.INTERNAL_CONTENT_URI;
    private static final int FLAGS=View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY|View.SYSTEM_UI_FLAG_FULLSCREEN|
        View.SYSTEM_UI_FLAG_HIDE_NAVIGATION|View.SYSTEM_UI_FLAG_LAYOUT_STABLE|View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN|View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION;
    private void applySkin(String id){
        final int color;
        switch(id){
            case "indigo":color=0xff101226;break;
            case "amber":color=0xff191410;break;
            case "black":color=0xff000000;break;
            case "cloud":color=0xffeff3f8;break;
            default:color=0xff0b1016;
        }
        Window w=getWindow();
        w.setStatusBarColor(color);w.setNavigationBarColor(color);
        if(Build.VERSION.SDK_INT>=28)w.setNavigationBarDividerColor(color);
        w.setBackgroundDrawable(new android.graphics.drawable.ColorDrawable(color));
        immersiveFlags=FLAGS;
        if("cloud".equals(id))immersiveFlags|=View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR|View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
        w.getDecorView().setSystemUiVisibility(immersiveFlags);
        if(web!=null)web.setBackgroundColor(color);
    }
    @Override public void onCreate(Bundle saved){
        super.onCreate(saved);
        Window window=getWindow();
        // All Deck pages share this window. Keep it lit only while visible.
        // Do not wake a display that the user switched off with the power key.
        window.addFlags(WindowManager.LayoutParams.FLAG_SECURE |
            WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        // Let the background paint both short edges. The UI keeps equal margins
        // on the left and right so a 180-degree rotation never moves the clock.
        if(Build.VERSION.SDK_INT>=28){
            WindowManager.LayoutParams layout=window.getAttributes();
            layout.layoutInDisplayCutoutMode=WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
            window.setAttributes(layout);
        }
        window.getDecorView().setSystemUiVisibility(FLAGS);
        prefs=getSharedPreferences("deck",MODE_PRIVATE);
        completed=getSharedPreferences("completed_v1",MODE_PRIVATE);
        alertVolume=boundedVolume(prefs.getInt("alertVolume",100));
        finishVolume=boundedVolume(prefs.getInt("finishVolume",100));
        // Older installations used "silent" as a ringtone. It is now a mode.
        if("silent".equals(prefs.getString("tone","default"))){
            prefs.edit().putString("alertMode","vibrate").putString("tone","default")
                .putString("toneTitle","系统默认").apply();
        }
        try{
            android.content.pm.PackageInfo info=getPackageManager().getPackageInfo(getPackageName(),0);
            phoneVersion=info.versionName;
            links=new LinkMonitor(this);
            peers=new Peers(prefs,this::reply,links,info.versionCode,
                ()->visible&&panelFocused&&onlinePCs==0&&pendingActions==0&&
                    !screen.startsWith("pair")&&!screen.startsWith("exit"));
        }catch(Exception e){Toast.makeText(this,"无法加载配对信息",Toast.LENGTH_LONG).show();finish();return;}
        capacityMeter=new CapacityMeter(this,reading->reply("meter",reading));
        phoneBattery.setMeter(capacityMeter);
        web=new WebView(this);
        android.widget.FrameLayout panel=new android.widget.FrameLayout(this);
        panel.addView(web,ViewGroup.LayoutParams.MATCH_PARENT,ViewGroup.LayoutParams.MATCH_PARENT);
        setContentView(panel);
        keyboardLayout=new KeyboardLayout(panel,web);
        // Reject touch events flagged as obscured, including on the approval buttons.
        web.setFilterTouchesWhenObscured(true);
        window.getDecorView().setOnSystemUiVisibilityChangeListener(this::onBarsChanged);
        applySkin(prefs.getString("skin","mint"));web.setOverScrollMode(View.OVER_SCROLL_NEVER);
        web.setVerticalScrollBarEnabled(false);web.setHorizontalScrollBarEnabled(false);
        WebSettings s=web.getSettings();s.setJavaScriptEnabled(true);s.setBlockNetworkLoads(true);
        s.setAllowContentAccess(false);s.setAllowFileAccess(false);s.setAllowFileAccessFromFileURLs(false);
        s.setAllowUniversalAccessFromFileURLs(false);s.setDomStorageEnabled(false);s.setTextZoom(100);
        web.setWebViewClient(new WebViewClient(){
            @Override public boolean shouldOverrideUrlLoading(WebView w,WebResourceRequest r){return true;}
            @Override public WebResourceResponse shouldInterceptRequest(WebView w,WebResourceRequest r){
                String path=r.getUrl().toString();
                if(path.matches("file:///android_asset/(index[.]html|deck[.]css|deck[.]js)"))return null;
                return new WebResourceResponse("text/plain","UTF-8",new ByteArrayInputStream(new byte[0]));
            }
        });
        web.addJavascriptInterface(new Bridge(),"Deck");web.loadUrl("file:///android_asset/index.html");
    }
    // Screen pinning is controlled by Android. Only report an active mode after
    // the OS confirms it. Keep the user-visible unpin gesture and exit flow intact.
    private volatile boolean panelFocused,watchPin;
    private int lastPin=-1;
    private int pinMode(){
        try{
            return getSystemService(ActivityManager.class).getLockTaskModeState();
        }catch(RuntimeException unavailable){return ActivityManager.LOCK_TASK_MODE_NONE;}
    }
    private void refreshPin(){
        if(!visible||web==null||!watchPin)return;
        int mode=pinMode();
        if(lastPin==mode)return;
        lastPin=mode;
        try{reply("pin",new JSONObject().put("mode",mode));}catch(Exception ignored){}
    }
    private void requestPin(){
        if(!visible||!panelFocused||web==null)return;
        if(pinMode()==ActivityManager.LOCK_TASK_MODE_NONE){
            try{startLockTask();}
            catch(RuntimeException unavailable){
                Toast.makeText(this,"请在系统中开启屏幕固定",Toast.LENGTH_LONG).show();
            }
        }
        // A vendor pinning confirmation can be delayed and the activity may
        // keep focus throughout. These callbacks check state, never click it.
        main.postDelayed(this::refreshPin,380);
        main.postDelayed(this::refreshPin,1600);
        main.postDelayed(this::refreshPin,4500);
    }
    private final Runnable restorePanelBars=()->{
        if(web!=null&&visible&&panelFocused&&pinMode()!=ActivityManager.LOCK_TASK_MODE_NONE)
            getWindow().getDecorView().setSystemUiVisibility(immersiveFlags);
    };
    private void onBarsChanged(int flags){
        main.removeCallbacks(restorePanelBars);
        final int hidden=View.SYSTEM_UI_FLAG_FULLSCREEN|View.SYSTEM_UI_FLAG_HIDE_NAVIGATION;
        if(visible&&panelFocused&&(flags&hidden)!=hidden)
            main.postDelayed(restorePanelBars,350);
    }
    @Override public void onWindowFocusChanged(boolean focus){
        super.onWindowFocusChanged(focus);
        panelFocused=focus;
        if(focus){
            getWindow().getDecorView().setSystemUiVisibility(immersiveFlags);
            refreshPin();
        }else{
            approval.clear();
            if(visible&&web!=null&&watchPin)
                web.evaluateJavascript("if(typeof panelFocusLost==='function')panelFocusLost()",null);
        }
    }
    @Override protected void onResume(){
        super.onResume();visible=true;
        if(peers!=null)peers.foreground();
        if(links!=null)links.mark("resume");
        if(web!=null){web.onResume();phoneBattery.resume(this);refreshPin();}
    }
    @Override protected void onPause(){
        visible=false;main.removeCallbacks(restorePanelBars);phoneBattery.pause(this);approval.clear();stopTone();
        if(peers!=null)peers.background();
        if(links!=null)links.mark("pause");
        if(web!=null){web.evaluateJavascript("pauseApproval()",null);web.onPause();}
        super.onPause();
    }
    @Override protected void onDestroy(){
        if(keyboardLayout!=null)keyboardLayout.release();
        if(links!=null)links.release();if(capacityMeter!=null)capacityMeter.close();stopTone();
        main.removeCallbacksAndMessages(null);sounds.shutdownNow();if(peers!=null)peers.shutdown();
        if(web!=null){web.removeJavascriptInterface("Deck");web.destroy();web=null;}
        super.onDestroy();
    }
    @Override public void onBackPressed(){if(web!=null)web.evaluateJavascript("back()",null);}
    private void reply(String type,JSONObject obj){
        if("answer".equals(type)&&obj.optBoolean("ok"))answersDelivered++;
        String js="receive("+JSONObject.quote(type)+",JSON.parse("+JSONObject.quote(obj.toString())+"))";
        runOnUiThread(()->{if(web!=null)web.evaluateJavascript(js,null);});
    }
    private void error(String type,String message){
        try{reply(type,new JSONObject().put("error",message));}catch(Exception ignored){}
    }
    private void authorizeExit(){
        KeyguardManager km=getSystemService(KeyguardManager.class);
        Intent intent=km.createConfirmDeviceCredentialIntent("退出 Agent Deck","验证后返回系统桌面");
        if(intent!=null){try{startActivityForResult(intent,21);return;}catch(Exception ignored){}}
        if(!km.isDeviceSecure())reply("exit",new JSONObject());
        else error("exit","暂时无法调用系统验证");
    }
    private void leave(){try{stopLockTask();}catch(Exception ignored){}finishAndRemoveTask();}
    @Override protected void onActivityResult(int req,int result,Intent data){
        super.onActivityResult(req,result,data);
        if(req==21&&result==RESULT_OK)leave();
        if((req==PICK_AUDIO || req==PICK_FINISH) && result==RESULT_OK && data!=null && data.getData()!=null){
            Uri source=data.getData();
            sounds.execute(()->importAudio(source,req==PICK_FINISH));
        }
    }


    // Only anonymous UI state for local adb diagnostics. No URLs, session data or decisions.
    @Override public void dump(String prefix,FileDescriptor fd,PrintWriter writer,String[] args){
        super.dump(prefix,fd,writer,args);
        writer.println(prefix+"CodexDeck screen="+screen+" alerts="+alerts+" audioStarted="+plays+
            " vibrationsRequested="+vibrations+" mode="+alertMode().key+" volume="+alertVolume+
            " theme="+prefs.getString("skin","mint")+peerDiagnostics()+
            " online="+onlinePCs+" running="+runningSessions+" actionable="+pendingActions+" hints="+passiveNotices+
            " homeScope="+dashboardScope+" homeCards="+dashboardCards+
            " trends="+trendTiles+" minSamples="+trendSamples+
            " questions="+questionAlerts+" sent="+answersSent+" delivered="+answersDelivered+
            " completions="+completions+" finishMode="+mode(true).key+" finishVolume="+finishVolume+
            " history="+pendingFinishes+" pinMode="+pinMode()+" obscuredFilter="+(web!=null&&web.getFilterTouchesWhenObscured())+
            " keepScreenOn="+((getWindow().getAttributes().flags&WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)!=0)+
            phoneBattery.diagnostic()+(capacityMeter==null?"":capacityMeter.diagnostic()));
    }
    private String peerDiagnostics(){
        try{
            JSONArray list=new JSONArray(peers.summary());
            java.util.StringJoiner versions=new java.util.StringJoiner(",");
            java.util.StringJoiner sessions=new java.util.StringJoiner(",");
            java.util.StringJoiner results=new java.util.StringJoiner(",");
            for(int i=0;i<list.length();i++){
                String peer=list.getJSONObject(i).getString("peerId");
                ConnectionLog log=links.attach(peer);
                sessions.add(log.sessionCounts());
                results.add(log.lastResult());
                String version=list.getJSONObject(i).optString("lastVersion","");
                versions.add(version.matches("[0-9]+([.][0-9]+){1,3}")?version:"-");
            }
            JSONObject retry=new JSONObject(peers.retryStatus());
            return " paired="+list.length()+" lastVersions="+versions+" peerSessions="+sessions+" lastPoll="+results+
                " retry="+retry.optInt("rounds")+"/"+retry.optInt("limit")+
                " retryPaused="+retry.optBoolean("paused")+" wifiTried="+retry.optBoolean("wifiTried");
        }catch(Exception ignored){return " paired=0";}
    }
    enum AlertMode {
        BOTH("both",true,true), SOUND("sound",true,false), VIBRATE("vibrate",false,true), OFF("off",false,false);
        final String key;
        final boolean audio,haptic;
        AlertMode(String key,boolean audio,boolean haptic){
            this.key=key;this.audio=audio;this.haptic=haptic;
        }
        static AlertMode parse(String key){
            for(AlertMode m:values())if(m.key.equals(key))return m;
            return BOTH;
        }
    }
    private AlertMode alertMode(){return AlertMode.parse(prefs.getString("alertMode","both"));}
    private AlertMode mode(boolean finish){return finish?AlertMode.parse(prefs.getString("finishMode","sound")):alertMode();}
    private void readTones(){
        JSONArray rows=new JSONArray();
        try(Cursor c=getContentResolver().query(BUILT_IN,new String[]{"_id","title"},
                "is_notification=1",null,"title ASC")){
            if(c!=null)while(c.moveToNext()){
                String id=Long.toString(c.getLong(0)),title=c.getString(1);
                if(title==null||title.trim().isEmpty())continue;
                tones.put(id,title);
                rows.put(new JSONObject().put("id",id).put("name",title));
            }
        }catch(Exception ignored){} // The default and document picker remain available.
        sendTones(rows,false);sendTones(null,true);
    }
    private void sendTones(JSONArray rows,boolean finish){
        try{
            String value=prefs.getString(finish?"finishTone":"tone","default");
            JSONObject result=new JSONObject().put("id",value).put("mode",mode(finish).key)
                .put("volume",finish?finishVolume:alertVolume).put("scope",finish?"finish":"request")
                .put("name",prefs.getString(finish?"finishTitle":"toneTitle","系统默认"))
                .put("custom",prefs.getString(finish?"finishCustom":"customTitle",""));
            if(rows!=null)result.put("list",rows);
            reply("tones",result);
        }catch(Exception ignored){}
    }
    private void setTone(String id,boolean finish){
        if(id==null)return;
        String label=id.equals("default")?"系统默认":
            id.equals("custom")?prefs.getString(finish?"finishCustom":"customTitle",""):tones.get(id);
        if(label==null||label.isEmpty())return;
        prefs.edit().putString(finish?"finishTone":"tone",id).putString(finish?"finishTitle":"toneTitle",label).apply();
        sendTones(null,finish);
    }
    private void chooseAudio(boolean finish){
        if(!visible)return;
        if(getSystemService(ActivityManager.class).getLockTaskModeState()!=ActivityManager.LOCK_TASK_MODE_NONE){
            error("tones","选择本地文件前，请先解除系统屏幕固定");return;
        }
        stopTone();
        Intent picker=new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
            .setType("audio/*").putExtra(Intent.EXTRA_LOCAL_ONLY,true).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
        try{startActivityForResult(picker,finish?PICK_FINISH:PICK_AUDIO);}
        catch(Exception e){error("tones","手机文件选择器不可用，可以选用内置铃声");}
    }
    private File customAudio(boolean finish){return new File(getFilesDir(),finish?"finish.audio":"alert.audio");}
    private void importAudio(Uri source,boolean finish){
        // Copy only the selected clip. No persistent or broad storage permission is needed.
        File tmp=new File(getFilesDir(),"alert.tmp");
        try{
            if(!"content".equals(source.getScheme()))throw new IOException();
            String name="本地音频";
            try(Cursor cursor=getContentResolver().query(source,new String[]{OpenableColumns.DISPLAY_NAME},null,null,null)){
                if(cursor!=null && cursor.moveToFirst() && !cursor.isNull(0))name=cursor.getString(0);
            }catch(Exception ignored){}
            name=name.trim();
            if(name.isEmpty())name="本地音频";
            if(name.length()>100)name=name.substring(0,100);
            try(InputStream in=getContentResolver().openInputStream(source);FileOutputStream out=new FileOutputStream(tmp)){
                byte[] b=new byte[16384];int count,n=0;
                while((count=in.read(b))!=-1){
                    n+=count;
                    if(n>12*1024*1024){error("tones","请选择 12 MB 以内的音频");return;}
                    out.write(b,0,count);
                }
            }
            MediaMetadataRetriever check=new MediaMetadataRetriever();
            try{
                check.setDataSource(tmp.getAbsolutePath());
                if(!"yes".equals(check.extractMetadata(MediaMetadataRetriever.METADATA_KEY_HAS_AUDIO))
                    ||"yes".equals(check.extractMetadata(MediaMetadataRetriever.METADATA_KEY_HAS_VIDEO)))throw new IOException();
            }finally{check.release();}
            if(!tmp.renameTo(customAudio(finish)))throw new IOException();
            prefs.edit().putString(finish?"finishCustom":"customTitle",name).apply();
            setTone("custom",finish);
        }catch(Exception e){error("tones","无法使用这个文件，请选择手机里的音频");}
        finally{tmp.delete();}
    }
    private void stopTone(){
        if(player!=null){MediaPlayer old=player;player=null;old.release();}
    }
    // Set the gain for this player only. The shared Android notification stream
    // also carries other applications' alerts and must keep its existing level.
    static int boundedVolume(int level){return Math.min(100,Math.max(0,level));}
    static float gain(int level){return boundedVolume(level)/100f;}
    private void updateVolume(MediaPlayer m){
        float value=gain(playingFinish?finishVolume:alertVolume);
        m.setVolume(value,value);
    }
    private void soundFailed(MediaPlayer p,boolean fallback,boolean preview){
        if(p!=player)return;
        stopTone();
        if(fallback)playAudio("default",preview);
        if(preview)error("tones",fallback?"铃声不可用，已尝试系统默认音":"系统通知音不可用，请换一个铃声");
    }
    // Preview and actual approvals follow the same two independent settings.
    private void playReminder(boolean preview,boolean finish){
        stopTone();
        if(!visible)return;
        playingFinish=finish;
        AlertMode mode=mode(finish);
        if(mode==AlertMode.OFF)return;
        AudioManager am=getSystemService(AudioManager.class);
        int ringer=am.getRingerMode();
        if(ringer==AudioManager.RINGER_MODE_SILENT){
            if(preview)error("tones","手机已静音，请先检查响铃模式");
            return;
        }
        if(mode.haptic){
            try{
                getSystemService(Vibrator.class).vibrate(
                    VibrationEffect.createOneShot(250,VibrationEffect.DEFAULT_AMPLITUDE),notification);
                vibrations++;
            }catch(Exception ignored){}
        }
        if(!mode.audio)return;
        if((finish?finishVolume:alertVolume)==0){if(preview)error("tones","提醒音量为 0%，可拖动滑块调高");return;}
        if(ringer!=AudioManager.RINGER_MODE_NORMAL||am.getStreamVolume(AudioManager.STREAM_NOTIFICATION)==0){
            if(preview)error("tones","请检查手机的响铃模式和通知音量");return;
        }
        playAudio(prefs.getString(finish?"finishTone":"tone","default"),preview);
    }
    private void playAudio(String id,boolean preview){
        if(!visible)return;
        final boolean fallback=!id.equals("default");
        final MediaPlayer p=new MediaPlayer();player=p;
        try{
            p.setAudioAttributes(notification);p.setLooping(false);
            if(id.equals("custom")){
                try(FileInputStream in=new FileInputStream(customAudio(playingFinish))){p.setDataSource(in.getFD());}
            }else{
                Uri uri=fallback?ContentUris.withAppendedId(BUILT_IN,Long.parseLong(id)):
                    RingtoneManager.getDefaultUri(RingtoneManager.TYPE_NOTIFICATION);
                p.setDataSource(this,uri);
            }
            p.setOnCompletionListener(m->{if(m==player)stopTone();});
            p.setOnErrorListener((m,a,b)->{soundFailed(m,fallback,preview);return true;});
            p.setOnPreparedListener(m->{
                if(m!=player||!visible)return;
                try{
                    updateVolume(m);m.start();plays++;
                    main.postDelayed(()->{if(m==player)stopTone();},3000);
                }catch(Exception e){soundFailed(m,fallback,preview);}
            });
            p.prepareAsync();
        }catch(Exception e){soundFailed(p,fallback,preview);}
    }

    // No network request on the first tap. A separate, single-use key belongs to the
    // selected approval, and is invalidated when the activity leaves the foreground.
    static final class ApprovalGate {
        private String id="", key="";
        private long opened;
        synchronized void clear(){id="";key="";opened=0;}
        synchronized String begin(String request,long now){
            clear();
            if(request==null||!request.matches("(?:[0-9a-f]{64}:)?[0-9a-f]{32}"))return "";
            id=request;key=java.util.UUID.randomUUID().toString();opened=now;return key;
        }
        synchronized boolean accept(String request,String proof,long now){
            boolean valid=!key.isEmpty() && key.equals(proof) && id.equals(request)
                && now-opened>=550 && now-opened<90000;
            clear();return valid;
        }
    }
    private void postDecision(String id,String choice){
        peers.respond("decision",id,choice);
    }
    public class Bridge {
        @JavascriptInterface public String battery(){return phoneBattery.subscribe();}
        @JavascriptInterface public String estimator(){return capacityMeter.subscribe();}
        @JavascriptInterface public String editEstimate(String action,int n,int a,int b){
            if(!visible||!panelFocused||action==null)return "";
            boolean allowed="estimate".equals(screen)&&("auto".equals(action)||"pause".equals(action))
                || "meteredit".equals(screen)&&("design".equals(action)||"full".equals(action)||"segment".equals(action))
                || "meterclear".equals(screen)&&("clear".equals(action)||"restart".equals(action));
            return allowed?capacityMeter.edit(action,n,a,b):"";
        }
        @JavascriptInterface public String skin(){return prefs.getString("skin","mint");}
        @JavascriptInterface public boolean showTrends(){return prefs.getBoolean("showTrends",true);}
        @JavascriptInterface public void setShowTrends(boolean enabled){
            if(visible)prefs.edit().putBoolean("showTrends",enabled).apply();
        }
        @JavascriptInterface public void setSkin(String name){
            if(name==null||!name.matches("mint|indigo|amber|cloud|black"))return;
            prefs.edit().putString("skin",name).apply();
            runOnUiThread(()->applySkin(name));
        }
        @JavascriptInterface public void setAlertVolume(int level,boolean save){
            alertVolume=boundedVolume(level);
            if(save)prefs.edit().putInt("alertVolume",alertVolume).apply();
            runOnUiThread(()->{if(player!=null)try{updateVolume(player);}catch(IllegalStateException ignored){}});
        }
        @JavascriptInterface public void setFinishVolume(int level,boolean save){
            finishVolume=boundedVolume(level);
            if(save)prefs.edit().putInt("finishVolume",finishVolume).apply();
            runOnUiThread(()->{if(player!=null&&playingFinish)try{updateVolume(player);}catch(IllegalStateException ignored){}});
        }
        @JavascriptInterface public String appVersion(){return phoneVersion;}
        @JavascriptInterface public String host(){return peers.first();}
        @JavascriptInterface public String peers(){return peers.summary();}
        @JavascriptInterface public String retryStatus(){return peers.retryStatus();}
        @JavascriptInterface public boolean chooseRetry(boolean resume){
            return visible&&panelFocused&&peers.chooseRetry(resume);
        }
        @JavascriptInterface public String defaultPeer(){return peers.defaultPeer();}
        @JavascriptInterface public boolean setDefaultPeer(String id){return visible&&peers.setDefaultPeer(id);}
        @JavascriptInterface public String connectionEvents(String id){return visible?links.view(id):"{}";}
        @JavascriptInterface public void linkStale(String id){if(visible)links.stale(id);}
        @JavascriptInterface public boolean ready(){return peers.ready();}
        @JavascriptInterface public void poll(){if(visible)peers.poll(null);}
        @JavascriptInterface public void pollSince(String cursors){
            if(!visible)return;
            JSONObject map=null;
            try{map=new JSONObject(cursors);}catch(Exception ignored){}
            peers.poll(map);
        }
        @JavascriptInterface public void counts(int online,int running,int pending,int hints){
            onlinePCs=online;runningSessions=running;pendingActions=pending;passiveNotices=hints;
        }
        @JavascriptInterface public void dashboard(int scope,int cards,int plots,int samples){
            dashboardScope=scope;dashboardCards=cards;
            trendTiles=plots;trendSamples=samples;
        }
        // Keep only a one-way reminder identifier in the local history.
        @JavascriptInterface public String noticeKey(String route){
            if(Peers.split(route)==null)return "";
            try{return Peers.id(route.getBytes(java.nio.charset.StandardCharsets.US_ASCII)).substring(0,24);}
            catch(Exception ignored){return "";}
        }
        @JavascriptInterface public String readHistory(String id){
            return peers.get(id)==null?"":completed.getString(id,"");
        }
        @JavascriptInterface public boolean saveHistory(String id,String json){
            if(peers.get(id)==null||json==null||json.isEmpty())return false;
            return completed.edit().putString(id,json).commit();
        }
        @JavascriptInterface public void probe(String addr){if(visible)peers.probe(addr);}
        @JavascriptInterface public void connect(String challenge,String pin){if(visible)peers.pair(challenge,pin);}
        @JavascriptInterface public void remove(String id){
            if(visible&&peers.get(id)!=null){
                approval.clear();peers.remove(id);completed.edit().remove(id).commit();
            }
        }
        @JavascriptInterface public void rename(String id,String label){if(visible)peers.rename(id,label);}
        @JavascriptInterface public void answer(String id,String choices){
            if(visible&&panelFocused&&choices!=null&&choices.length()<=30000&&Peers.split(id)!=null){
                answersSent++;peers.respond("answer",id,choices);
            }else error("answer","请重新核对答案");
        }
        @JavascriptInterface public void page(String name){
            if(name!=null && name.matches("(home|retryPage|review|desktop|confirm|settings|battery|estimate|meteredit|meterlog|meterclear|pair|sound|exit|question|finished|recent|inbox|computers|pcPicker|manage|linklog|forget)(-[0-9]{1,4})?"))screen=name;
        }
        @JavascriptInterface public void notifyRequest(){
            runOnUiThread(()->{if(visible){alerts++;playReminder(false,false);}});
        }
        @JavascriptInterface public void notifyQuestion(){
            runOnUiThread(()->{if(visible){questionAlerts++;playReminder(false,false);}});
        }
        @JavascriptInterface public boolean completionEnabled(){return mode(true)!=AlertMode.OFF;}
        @JavascriptInterface public void notifyFinish(){
            runOnUiThread(()->{if(visible&&mode(true)!=AlertMode.OFF){completions++;playReminder(false,true);}});
        }
        @JavascriptInterface public void loadTones(){sounds.execute(()->readTones());}
        @JavascriptInterface public void setAlertMode(String mode){
            if(!AlertMode.parse(mode).key.equals(mode)||"off".equals(mode))return;
            prefs.edit().putString("alertMode",mode).apply();
            runOnUiThread(()->Main.this.stopTone());
            sendTones(null,false);
        }
        @JavascriptInterface public void setFinishMode(String mode){
            if(!AlertMode.parse(mode).key.equals(mode))return;
            prefs.edit().putString("finishMode",mode).apply();
            runOnUiThread(()->Main.this.stopTone());sendTones(null,true);
        }
        @JavascriptInterface public void selectTone(String id){setTone(id,false);}
        @JavascriptInterface public void selectFinishTone(String id){setTone(id,true);}
        @JavascriptInterface public void pickFinishAudio(){runOnUiThread(()->chooseAudio(true));}
        @JavascriptInterface public void previewFinish(){runOnUiThread(()->playReminder(true,true));}
        @JavascriptInterface public void pickAudio(){runOnUiThread(()->chooseAudio(false));}
        @JavascriptInterface public void previewTone(){runOnUiThread(()->playReminder(true,false));}
        @JavascriptInterface public void stopTone(){runOnUiThread(()->Main.this.stopTone());}
        @JavascriptInterface public void leaveUnsecured(){
            runOnUiThread(()->{if(visible && !getSystemService(KeyguardManager.class).isDeviceSecure())leave();});
        }
        @JavascriptInterface public String beginApproval(String id){
            return visible&&panelFocused ? approval.begin(id,SystemClock.elapsedRealtime()) : "";
        }
        @JavascriptInterface public void cancelApproval(){approval.clear();}
        @JavascriptInterface public void confirmOnce(String id,String proof){
            if(approval.accept(id,proof,SystemClock.elapsedRealtime()) && visible && panelFocused)postDecision(id,"allow");
            else error("decision","确认已失效，请重新审核");
        }
        @JavascriptInterface public void decide(String id,String choice){
            approval.clear();
            if(visible && panelFocused && ("pass".equals(choice)||"deny".equals(choice)))postDecision(id,choice);
            else error("decision","未提交，请重新审核");
        }
        @JavascriptInterface public void historyCount(int count){pendingFinishes=Math.max(0,count);}
        @JavascriptInterface public int pinMode(){watchPin=true;return Main.this.pinMode();}
        @JavascriptInterface public void pin(){runOnUiThread(Main.this::requestPin);}
        @JavascriptInterface public void exitApp(){runOnUiThread(()->authorizeExit());}
    }
}
