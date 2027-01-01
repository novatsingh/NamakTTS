package org.namak.namaktts.check;

import android.app.Instrumentation;
import android.app.Activity;
import android.os.Bundle;
import java.io.*;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.file.*;
import java.util.HashSet;
import java.util.Arrays;
import org.namak.namaktts.MainActivity;

/** Test-only APK. Calls the installed app's JNI entry point on its normal stack size. */
public final class SpeechTests extends Instrumentation {
    @Override public void onCreate(Bundle args) {
        super.onCreate(args);
        start();
    }
    @Override public void onStart() {
        new Thread(null, this::runChecks, "SpeechTest", 16*1024*1024).start();
    }
    private byte[] utterance(File dir, String line, String style, int frames) throws IOException {
        File src = new File(dir, "input"), dst = new File(dir, "voice.wav");
        Files.write(src.toPath(), line.getBytes("UTF-8"));
        Files.deleteIfExists(dst.toPath());
        String err=MainActivity.runNative(dir.getPath(),src.getPath(),dst.getPath(),style);
        if (!err.isEmpty()) throw new IOException(err);
        byte[] bytes=Files.readAllBytes(dst.toPath());
        ByteBuffer pcm=ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN);
        if (bytes.length<=44 || pcm.getInt(0)!=0x46464952 || pcm.getInt(8)!=0x45564157 ||
            pcm.getShort(20)!=1 || pcm.getShort(22)!=1 || pcm.getInt(24)!=24000 ||
            pcm.getShort(34)!=16 || pcm.getInt(40)!=bytes.length-44) throw new IOException("Bad WAV");
        if (frames>0 && Math.abs((bytes.length-44)/2-frames)>1024) throw new IOException("Duration mismatch");
        int peak=0;
        for(int i=44;i<bytes.length;i+=2) peak=Math.max(peak, Math.abs((int)pcm.getShort(i)));
        if(peak<256 || peak>=32767) throw new IOException("Silent or clipped output");
        return bytes;
    }
    private void runChecks() {
        Bundle results=new Bundle();
        int count=0;
        try {
            File dir=new File(getTargetContext().getCacheDir(),"speech-test");
            dir.mkdirs();
            for(String name:new String[]{"front.bin","weights.bin"}) {
                try(InputStream data=getTargetContext().getAssets().open(name)) {
                    Files.copy(data,new File(dir,name).toPath(),StandardCopyOption.REPLACE_EXISTING);
                }
            }
            try(BufferedReader reader=new BufferedReader(new InputStreamReader(
                getContext().getAssets().open("scripts.tsv"),"UTF-8"))) {
                String row;
                while ((row=reader.readLine())!=null) {
                    int tab=row.indexOf('\t');
                    utterance(dir,row.substring(tab+1),"natural",Integer.parseInt(row.substring(0,tab)));
                    count++;
                }
            }
            HashSet<Integer> voices=new HashSet<>();
            for(String s:"natural calm happy serious excited sad angry afraid disgusted".split(" ")) {
                voices.add(Arrays.hashCode(utterance(dir,
                   "The train leaves at seven in the morning. Please meet me at the station.",s,0)));
            }
            if(count!=21 || voices.size()!=9) throw new IOException("Missing prompt or duplicate style");
            results.putString("stream","NAMAK_TEST_OK 21/21 prompts, 9/9 styles, 24 kHz mono, no clipping");
            finish(Activity.RESULT_OK,results);
        } catch(Throwable e) {
            results.putString("stream","Failed after "+count+" prompts. "+e);
            finish(Activity.RESULT_CANCELED,results);
        }
    }
}
