package org.namak.namaktts;

import android.app.*;
import android.graphics.*;
import android.graphics.drawable.*;
import android.os.*;
import android.widget.*;
import android.view.*;
import android.content.*;
import android.net.Uri;
import android.media.MediaPlayer;
import java.io.*;
import java.nio.file.Files;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.*;

public final class MainActivity extends Activity {
    static { System.loadLibrary("speech"); }
    private static final boolean TTS=true;
    private static final int BG=0xff091019, CARD=0xff152231, LIGHT=0xffeff6ff, MUTED=0xffb8c6d9;
    private static final int ACCENT=TTS?0xffffad7b:0xff91d6ff;
    private static final String TITLE=TTS?"NamakTTS":"NamakSSR";
    private static final ExecutorService WORKER=Executors.newSingleThreadExecutor(
        r -> new Thread(null,r,"Speech",16*1024*1024));
    public static synchronized native String runNative(String data,String source,String output,String style);
    private EditText editor;
    private TextView status,result;
    private Button go,save,play,choose;
    private Spinner styles;
    private LinearLayout body;
    private File output;
    private Uri input;
    private MediaPlayer player;
    private int dp(int px){return Math.round(px*getResources().getDisplayMetrics().density);}
    private GradientDrawable bg(int color){
        GradientDrawable g=new GradientDrawable();g.setColor(color);g.setCornerRadius(dp(16));return g;
    }
    private void add(View v,int top){
        LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,-2);
        lp.topMargin=dp(top);body.addView(v,lp);
    }
    private TextView label(String s,int size,int color,int top){
        TextView t=new TextView(this);t.setText(s);t.setTextSize(size);t.setTextColor(color);
        t.setLineSpacing(dp(2),1);add(t,top);return t;
    }
    private Button button(String s,boolean primary,View.OnClickListener click){
        Button b=new Button(this);b.setText(s);b.setAllCaps(false);b.setTextSize(17);
        b.setMinHeight(dp(54));b.setTextColor(primary?BG:LIGHT);
        b.setBackground(bg(primary?ACCENT:CARD));b.setOnClickListener(click);add(b,12);return b;
    }
    @Override protected void onCreate(Bundle state){
        super.onCreate(state);
        ScrollView sc=new ScrollView(this);sc.setBackgroundColor(BG);sc.setFillViewport(true);
        sc.setOnApplyWindowInsetsListener((v,i)->{
            v.setPadding(i.getSystemWindowInsetLeft(),i.getSystemWindowInsetTop(),i.getSystemWindowInsetRight(),i.getSystemWindowInsetBottom());return i;
        });
        body=new LinearLayout(this);body.setOrientation(LinearLayout.VERTICAL);body.setPadding(dp(22),dp(24),dp(22),dp(40));
        sc.addView(body);setContentView(sc);
        String version="";
        try { version=getPackageManager().getPackageInfo(getPackageName(),0).versionName; }
        catch(android.content.pm.PackageManager.NameNotFoundException ignored) {}
        label("N A M A K    /    O F F L I N E    /    "+version,12,ACCENT,0).setTypeface(Typeface.MONOSPACE);
        label(TITLE,37,LIGHT,10).setTypeface(Typeface.DEFAULT_BOLD);
        label(TTS?"English text to speech  ·  24 kHz":"English speech to text  ·  65M",16,MUTED,2);
        if(TTS){
            editor=new EditText(this);editor.setText("The train leaves at seven in the morning. Please meet me at the station.");
            editor.setHint("Enter your English text");editor.setHintTextColor(MUTED);
            editor.setTextColor(LIGHT);editor.setTextSize(18);editor.setGravity(Gravity.TOP);
            editor.setPadding(dp(16),dp(16),dp(16),dp(16));editor.setMinLines(4);editor.setMaxLines(8);
            editor.setBackground(bg(CARD));add(editor,24);
            label("Speaking style",14,MUTED,18);
            styles=new Spinner(this);
            styles.setAdapter(new ArrayAdapter<String>(this,android.R.layout.simple_spinner_dropdown_item,
                new String[]{"natural","calm","happy","serious","excited","sad","angry","afraid","disgusted"}));
            add(styles,4);
        }else{
            label("Try the train announcement or choose an MP3 or 16 kHz mono PCM16 WAV file.",17,LIGHT,26);
            choose=button("Choose audio",false,v->startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT)
                .setType("audio/*").addCategory(Intent.CATEGORY_OPENABLE),1));
        }
        go=button(TTS?"Generate speech":"Transcribe sample",true,v->generate());
        status=label("Ready   /   Runs on this device",14,MUTED,18);
        result=label("",18,LIGHT,8);result.setTextIsSelectable(true);
        play=button("Play speech",false,v->play());play.setVisibility(View.GONE);
        save=button(TTS?"Save WAV":"Save transcript",false,v->startActivityForResult(
            new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
            .setType(TTS?"audio/wav":"text/plain").putExtra(Intent.EXTRA_TITLE,TTS?"speech.wav":"transcript.txt"),2));
        save.setVisibility(View.GONE);
    }
    private void play(){
        if(player!=null)player.release();
        try{player=new MediaPlayer();player.setDataSource(output.getPath());player.prepare();player.start();}
        catch(IOException e){status.setText("Could not play audio. Try saving the WAV.");}
    }
    private void copy(InputStream stream,OutputStream target)throws IOException{
        try(InputStream in=stream;OutputStream out=target){
            if(in==null||out==null)throw new IOException("File unavailable");
            byte[] buf=new byte[65536];int n,total=0;
            while((n=in.read(buf))!=-1){
                total+=n;if(total>268435456)throw new IOException("Choose a file under 256 MiB.");
                out.write(buf,0,n);
            }
        }
    }
    private File unpack(String name)throws IOException{
        File file=new File(getFilesDir(),name);
        if(!file.exists()){
            File temp=new File(getFilesDir(),name+".tmp");
            copy(getAssets().open(name),new FileOutputStream(temp));
            if(!temp.renameTo(file))throw new IOException("Could not install model");
        }
        return file;
    }
    private void generate(){
        if(player!=null){player.release();player=null;}
        final String message=TTS?editor.getText().toString().trim():"";
        final String style=TTS?styles.getSelectedItem().toString():"";
        final Uri audio=input;
        status.setText(TTS?"Generating speech…":"Transcribing audio…");
        go.setEnabled(false);if(choose!=null)choose.setEnabled(false);
        save.setVisibility(View.GONE);play.setVisibility(View.GONE);result.setText("");
        WORKER.execute(()->{
            File src=new File(getCacheDir(),"input");
            File dest=new File(getCacheDir(),TTS?"speech.wav":"transcript.txt");
            try{
                File data=getFilesDir();dest.delete();
                if(TTS){
                    unpack("weights.bin");unpack("front.bin");
                    Files.write(src.toPath(),message.getBytes(StandardCharsets.UTF_8));
                }else{
                    data=unpack("namakssr-65m.q8");
                    copy(audio==null?getAssets().open("train.wav"):getContentResolver().openInputStream(audio),new FileOutputStream(src));
                }
                String err=runNative(data.getPath(),src.getPath(),dest.getPath(),style);
                if(!err.isEmpty())throw new IOException(err);
                String answer=TTS?String.format(java.util.Locale.US,"%.1f seconds  ·  WAV",(dest.length()-44)/48000.0):
                    new String(Files.readAllBytes(dest.toPath()),StandardCharsets.UTF_8).trim();
                runOnUiThread(()->{
                    if(isDestroyed())return;
                    output=dest;status.setText("Complete");result.setText(answer.isEmpty()?"No speech detected":answer);
                    if(TTS)play.setVisibility(View.VISIBLE);
                    save.setVisibility(View.VISIBLE);
                });
            }catch(Exception e){runOnUiThread(()->status.setText("Try again. "+e.getMessage()));}
            finally{src.delete();runOnUiThread(()->{go.setEnabled(true);if(choose!=null)choose.setEnabled(true);});}
        });
    }
    @Override protected void onActivityResult(int request,int code,Intent data){
        super.onActivityResult(request,code,data);
        if(code!=RESULT_OK||data==null||data.getData()==null)return;
        if(request==1){
            input=data.getData();go.setText("Transcribe selected audio");status.setText("Audio selected");
            result.setText("");save.setVisibility(View.GONE);
        }else if(request==2&&output!=null){
            final File file=output;
            WORKER.execute(()->{
                try{copy(new FileInputStream(file),getContentResolver().openOutputStream(data.getData()));
                    runOnUiThread(()->status.setText("File saved"));}
                catch(Exception e){runOnUiThread(()->status.setText("Could not save file"));}
            });
        }
    }
    @Override protected void onDestroy(){if(player!=null)player.release();super.onDestroy();}
}
