package org.namak.runtime;

import android.app.Activity;
import android.content.SharedPreferences;
import android.graphics.*;
import android.graphics.drawable.GradientDrawable;
import android.os.Bundle;
import android.view.*;
import android.widget.*;
import static java.nio.charset.StandardCharsets.UTF_8;

public final class MainActivity extends Activity {
    static { System.loadLibrary("namak"); }
    private native byte[][] render(byte[] saved,int clicked);
    private final int ink=0xff183e35,paper=0xfff6f5ec,lime=0xffdafa83;
    private LinearLayout content,card;
    private SharedPreferences prefs;
    private int dp(int n){return Math.round(n*getResources().getDisplayMetrics().density);}
    private GradientDrawable round(int color,int radius){
        GradientDrawable d=new GradientDrawable();
        d.setColor(color);d.setCornerRadius(dp(radius));
        return d;
    }
    private void append(LinearLayout parent,View view,int gap){
        LinearLayout.LayoutParams params=new LinearLayout.LayoutParams(-1,-2);
        params.topMargin=dp(gap);
        parent.addView(view,params);
    }
    private TextView label(String text,int size,int color,String font){
        TextView v=new TextView(this);
        v.setText(text);v.setTextSize(size);v.setTextColor(color);
        v.setTypeface(Typeface.create(font,Typeface.NORMAL));
        v.setIncludeFontPadding(false);
        return v;
    }
    @Override public void onCreate(Bundle b){
        super.onCreate(b);
        prefs=getSharedPreferences("view",MODE_PRIVATE);
        ScrollView root=new ScrollView(this);
        root.setBackgroundColor(paper);
        root.setOnApplyWindowInsetsListener((v,w)->{
            v.setPadding(w.getSystemWindowInsetLeft(),w.getSystemWindowInsetTop(),
                         w.getSystemWindowInsetRight(),w.getSystemWindowInsetBottom());
            return w;
        });
        getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR);
        content=new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);
        content.setPadding(dp(23),dp(24),dp(23),dp(26));
        root.addView(content,new ScrollView.LayoutParams(-1,-2));
        setContentView(root);
        update(-1);
    }
    private static String text(byte[] value){return new String(value,UTF_8);}
    private void update(int index){
        byte[][] rows=render(prefs.getString("state","").getBytes(UTF_8),index);
        if(index>=0)prefs.edit().putString("state",text(rows[0])).apply();
        content.removeAllViews();
        card=null;
        TextView brand=label(getApplicationInfo().loadLabel(getPackageManager()).toString(),26,ink,"sans-serif-medium");
        brand.setCompoundDrawablesWithIntrinsicBounds(getApplicationInfo().icon,0,0,0);
        brand.setCompoundDrawablePadding(dp(10));
        brand.setGravity(Gravity.CENTER_VERTICAL);
        append(content,brand,0);
        for(int i=1;i<rows.length;i+=3){
            final int position=(i-1)/3;
            String kind=text(rows[i]),title=text(rows[i+1]),detail=text(rows[i+2]);
            switch(kind){
            case "title":
                card=null;
                append(content,label(title,32,ink,"serif"),28);
                break;
            case "metric":
                card=new LinearLayout(this);
                card.setOrientation(LinearLayout.VERTICAL);
                card.setBackground(round(ink,26));
                card.setPadding(dp(24),dp(18),dp(24),dp(23));
                append(content,card,18);
                append(card,label(title,68,lime,"sans-serif-medium"),0);
                append(card,label(detail,17,Color.WHITE,"sans-serif"),0);
                break;
            case "progress":
                int percent=Integer.parseInt(title);
                ProgressBar meter=new ProgressBar(this,null,android.R.attr.progressBarStyleHorizontal);
                meter.setProgress(percent);
                meter.setContentDescription(percent+"%");
                meter.setProgressTintList(android.content.res.ColorStateList.valueOf(card==null?ink:lime));
                meter.setProgressBackgroundTintList(android.content.res.ColorStateList.valueOf(0x55879981));
                append(card==null?content:card,meter,18);
                break;
            case "text":
                append(card==null?content:card,label(title,16,card==null?ink:Color.WHITE,"sans-serif"),10);
                break;
            case "action": case "button":
                card=null;
                boolean primary=kind.equals("action");
                Button b=new Button(this);
                b.setAllCaps(false);b.setText(title);b.setTextSize(17);
                b.setTypeface(Typeface.create("sans-serif-medium",Typeface.NORMAL));
                b.setBackground(round(primary?lime:0xffe6ebdf,18));
                b.setTextColor(ink);b.setElevation(0);b.setStateListAnimator(null);
                b.setMinHeight(dp(56));b.setPadding(dp(10),dp(10),dp(10),dp(10));
                b.setOnClickListener(view->update(position));
                append(content,b,primary?22:11);
                break;
            default:throw new IllegalStateException("Unknown control "+kind);
            }
        }
    }
}
