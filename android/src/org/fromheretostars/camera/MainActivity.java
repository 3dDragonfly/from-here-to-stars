package org.fromheretostars.camera;

import android.Manifest;
import android.app.Activity;
import android.content.pm.PackageManager;
import android.graphics.*;
import android.os.*;
import android.view.*;
import android.widget.*;
import android.util.Base64;
import org.json.*;
import java.io.*;
import java.security.SecureRandom;
import java.util.UUID;
import java.util.concurrent.*;

public final class MainActivity extends Activity {
    private TextureView preview;
    private TextView status;
    private CameraEngine camera;
    private BridgeServer server;
    private JSONObject connectionInfo;
    private volatile boolean resumed=false;
    private byte[] cachedPreview;
    private long previewTime;

    @Override public void onCreate(Bundle saved){
        super.onCreate(saved);getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        LinearLayout layout=new LinearLayout(this);layout.setOrientation(LinearLayout.VERTICAL);layout.setPadding(20,32,20,16);layout.setBackgroundColor(Color.rgb(8,12,20));
        TextView title=new TextView(this);title.setText("From Here to Stars");title.setTextSize(25);title.setTextColor(Color.rgb(238,145,118));layout.addView(title);
        TextView help=new TextView(this);help.setText("Forbind fra AstroCam på computeren.\nTillad kamera, og lad denne app være åben.");help.setTextColor(Color.rgb(183,196,212));help.setPadding(0,12,0,12);layout.addView(help);
        preview=new TextureView(this);layout.addView(preview,new LinearLayout.LayoutParams(-1,0,1));
        status=new TextView(this);status.setTextColor(Color.rgb(159,216,193));status.setTextSize(15);status.setPadding(0,12,0,12);layout.addView(status);
        Button open=new Button(this);open.setText("Åbn kamera");open.setOnClickListener(v->requestCamera());layout.addView(open);
        Button close=new Button(this);close.setText("Stop kamera");close.setOnClickListener(v->{if(camera!=null)camera.closeCamera("Stopped on phone");});layout.addView(close);
        setContentView(layout);
        try{
            File connectionFile=new File(getFilesDir(),"connection.json");JSONObject connection;
            if(connectionFile.isFile())connection=Json.read(connectionFile);
            else{
                byte[] secret=new byte[32];new SecureRandom().nextBytes(secret);
                connection=Json.object("protocol",1,"port",8787,"token",Base64.encodeToString(secret,Base64.URL_SAFE|Base64.NO_WRAP|Base64.NO_PADDING),"installation_id",UUID.randomUUID().toString());
                Json.write(connectionFile,connection);
            }
            connectionInfo=connection;
        }catch(Exception e){status.setText("Kunne ikke starte: "+e.getMessage());return;}
        preview.setSurfaceTextureListener(new TextureView.SurfaceTextureListener(){
            public void onSurfaceTextureAvailable(SurfaceTexture texture,int width,int height){if(resumed)requestCamera();}
            public void onSurfaceTextureSizeChanged(SurfaceTexture texture,int width,int height){}
            public boolean onSurfaceTextureDestroyed(SurfaceTexture texture){if(camera!=null)camera.closeCamera("Preview closed");return true;}
            public void onSurfaceTextureUpdated(SurfaceTexture texture){}
        });
        if(checkSelfPermission(Manifest.permission.CAMERA)==PackageManager.PERMISSION_GRANTED)initializeBridge();
        else {status.setText("Tillad kamera for at forbinde til AstroCam");requestPermissions(new String[]{Manifest.permission.CAMERA},1);}
        new Handler(Looper.getMainLooper()).postDelayed(new Runnable(){public void run(){
            if(camera==null){if(!isFinishing())new Handler(Looper.getMainLooper()).postDelayed(this,1000);return;}
            JSONObject s=camera.status();JSONObject meta=s.optJSONObject("metadata");
            String text=s.optString("state")+"\n"+android.os.Build.MODEL;
            if(meta!=null)text+=" · fokus "+meta.optString("focus_diopters","—")+" dpt\nISO "+meta.optString("iso","—")+" · "+(meta.optDouble("exposure_ns",0)/1e9)+" s";
            status.setText(text);if(!isFinishing())new Handler(Looper.getMainLooper()).postDelayed(this,1000);
        }},1000);
    }
    private void initializeBridge(){
        if(camera!=null||connectionInfo==null)return;
        try{
            camera=new CameraEngine(this,preview,connectionInfo.getString("installation_id"),text->runOnUiThread(()->status.setText(text)));
            server=new BridgeServer(connectionInfo.getString("token"),camera,this::previewBytes);server.start();
        }catch(Exception e){if(camera!=null)camera.shutdown();camera=null;status.setText("Kunne ikke starte: "+e.getMessage());}
    }
    private void requestCamera(){
        if(!resumed||!preview.isAvailable())return;
        if(checkSelfPermission(Manifest.permission.CAMERA)!=PackageManager.PERMISSION_GRANTED){requestPermissions(new String[]{Manifest.permission.CAMERA},1);return;}
        initializeBridge();if(camera!=null)camera.openCamera();
    }
    @Override public void onRequestPermissionsResult(int code,String[] permissions,int[] results){super.onRequestPermissionsResult(code,permissions,results);if(code==1&&results.length>0&&results[0]==PackageManager.PERMISSION_GRANTED)requestCamera();}
    @Override protected void onResume(){super.onResume();resumed=true;if(preview!=null&&preview.isAvailable())requestCamera();}
    @Override protected void onPause(){resumed=false;if(camera!=null)camera.closeCamera("App is not in foreground");super.onPause();}
    @Override protected void onDestroy(){if(server!=null)server.close();if(camera!=null)camera.shutdown();super.onDestroy();}
    private synchronized byte[] previewBytes() throws Exception {
        if(!resumed||camera==null||!camera.isReady())throw new IllegalStateException("Camera preview is not ready");
        long now=SystemClock.elapsedRealtime();if(cachedPreview!=null&&now-previewTime<400)return cachedPreview;
        FutureTask<byte[]> task=new FutureTask<>(()->{
            if(!preview.isAvailable())throw new IllegalStateException("Preview unavailable");
            Bitmap bitmap=preview.getBitmap(480,640);if(bitmap==null)throw new IllegalStateException("No preview frame");
            try(ByteArrayOutputStream out=new ByteArrayOutputStream()){bitmap.compress(Bitmap.CompressFormat.JPEG,80,out);return out.toByteArray();}finally{bitmap.recycle();}
        });runOnUiThread(task);cachedPreview=task.get(3,TimeUnit.SECONDS);previewTime=now;return cachedPreview;
    }
}
