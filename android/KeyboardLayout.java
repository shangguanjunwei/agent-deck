package local.codex.deck;

import android.graphics.Rect;
import android.os.Build;
import android.view.View;
import android.view.ViewGroup;
import android.view.ViewTreeObserver;
import android.view.WindowInsets;

/** Fit the WebView to the portion of the immersive window above a docked keyboard. */
final class KeyboardLayout implements ViewTreeObserver.OnGlobalLayoutListener {
    private final View panel,web;
    private final Rect visible=new Rect();
    private final int[] xy=new int[2];
    private final int threshold;
    private final Runnable refresh=this::onGlobalLayout;

    KeyboardLayout(View panel,View web){
        this.panel=panel;this.web=web;
        threshold=Math.round(64*panel.getResources().getDisplayMetrics().density);
        panel.getViewTreeObserver().addOnGlobalLayoutListener(this);
        if(Build.VERSION.SDK_INT>=30){
            panel.setOnApplyWindowInsetsListener((v,insets)->{
                panel.removeCallbacks(refresh);panel.post(refresh);
                return insets;
            });
        }
    }

    // All operands are screen pixels. Measure the parent, never the already limited child.
    // If the OS has resized the parent, there is no additional keyboard height to subtract.
    static int height(int panelTop,int panelHeight,int visibleBottom,int imeTop,int threshold){
        int bottom=panelTop+panelHeight;
        if(imeTop>panelTop)bottom=Math.min(bottom,imeTop);
        if(visibleBottom>panelTop&&panelTop+panelHeight-visibleBottom>threshold)
            bottom=Math.min(bottom,visibleBottom);
        return bottom<panelTop+panelHeight?bottom-panelTop:ViewGroup.LayoutParams.MATCH_PARENT;
    }

    @Override public void onGlobalLayout(){
        if(!panel.isAttachedToWindow()||panel.getHeight()<=0)return;
        panel.getWindowVisibleDisplayFrame(visible);
        int imeTop=0;
        if(Build.VERSION.SDK_INT>=30){
            WindowInsets insets=panel.getRootWindowInsets();
            int inset=insets==null?0:insets.getInsets(WindowInsets.Type.ime()).bottom;
            if(inset>0){
                View root=panel.getRootView();root.getLocationOnScreen(xy);
                imeTop=xy[1]+root.getHeight()-inset;
            }
        }
        panel.getLocationOnScreen(xy);
        int fit=height(xy[1],panel.getHeight(),visible.bottom,imeTop,threshold);
        ViewGroup.LayoutParams params=web.getLayoutParams();
        if(params.height!=fit){params.height=fit;web.setLayoutParams(params);}
    }
    void release(){
        panel.removeCallbacks(refresh);
        panel.setOnApplyWindowInsetsListener(null);
        ViewTreeObserver observer=panel.getViewTreeObserver();
        if(observer.isAlive())observer.removeOnGlobalLayoutListener(this);
    }
}
