package local.codex.deck;
public class KeyboardChecks {
    public static void main(String[] args){
        for(int top: new int[]{0,14,120})for(int d=1;d<=4;d++){
            int height=d*360,min=64*d,b=top+height;
            assert KeyboardLayout.height(top,height,b,0,min)==-1;
            assert KeyboardLayout.height(top,height,b-48*d,0,min)==-1;
            assert KeyboardLayout.height(top,height,0,0,min)==-1;
            for(int usable=80;usable<=280;usable++){
                int h=d*usable;
                assert KeyboardLayout.height(top,height,top+h,0,min)==h;
                assert KeyboardLayout.height(top,h,top+h,0,min)==-1;
                assert KeyboardLayout.height(top,height,b,top+h,min)==h;
                assert KeyboardLayout.height(top,h,top+h,top+h,min)==-1;
                assert KeyboardLayout.height(top,height,top+h,top+h,min)==h;
                assert KeyboardLayout.height(top,height,b,0,min)==-1;
            }
        }
        System.out.println("PASS keyboard geometry: overlay, resized parent, insets, both signals, offset window, no stale margin on hide");
    }
}
