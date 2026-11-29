package org.fromheretostars.camera;

import android.app.Activity;
import android.hardware.*;
import android.os.*;
import android.graphics.Color;
import android.util.Base64;
import android.view.WindowManager;
import android.widget.*;
import org.json.*;
import java.io.File;
import java.security.SecureRandom;
import java.util.UUID;
import java.util.Locale;

/** Foreground orientation only: no camera, photos or location permission. */
public final class PointingActivity extends Activity implements SensorEventListener, BridgeServer.PointingSource {
    private SensorManager manager;
    private Sensor rotation;
    private BridgeServer server;
    private TextView display;
    private final Handler handler=new Handler(Looper.getMainLooper());
    private volatile boolean foreground;
    private float[] vector;
    private long sampleNanos;
    private int accuracy=SensorManager.SENSOR_STATUS_UNRELIABLE;
    private JSONObject connection;
    private boolean hasLocation;
    private double latitude,longitude,altitude;
    private final Runnable render=new Runnable(){public void run(){
        JSONObject s=sample();
        if(s.optBoolean("fresh"))display.setText(String.format(Locale.US,
            "Bagkamera, magnetisk nord\nRetning %.1f° · højde %.1f°\nPitch %.1f° · roll %.1f°\nMåling %.0f ms gammel\nKompasstatus %d/3\n\nGrov sensorpejling — kalibrér mod stjernerne.",
            s.optDouble("back_azimuth_magnetic_deg"),s.optDouble("back_altitude_deg"),
            s.optDouble("pitch_deg"),s.optDouble("roll_deg"),s.optDouble("age_ms"),s.optInt("accuracy")));
        else display.setText(rotation==null?"Denne telefon tilbyder ingen rotationssensor":"Venter på aktuelle sensordata…");
        if(!isFinishing())handler.postDelayed(this,250);
    }};
    @Override public void onCreate(Bundle saved){
        super.onCreate(saved);getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        LinearLayout layout=new LinearLayout(this);layout.setOrientation(LinearLayout.VERTICAL);layout.setPadding(24,40,24,24);layout.setBackgroundColor(Color.rgb(8,12,20));
        TextView title=new TextView(this);title.setText("From Here to Stars — Pejling");title.setTextColor(Color.rgb(238,145,118));title.setTextSize(24);layout.addView(title);
        TextView help=new TextView(this);help.setText("Hold appen åben, mens pc'en viser retningspile.\nRetningen gælder telefonens bagkamera.\nDer tages ingen billeder i denne visning.");help.setTextColor(Color.rgb(183,196,212));help.setPadding(0,24,0,24);layout.addView(help);
        display=new TextView(this);display.setTextColor(Color.rgb(159,216,193));display.setTextSize(21);layout.addView(display,new LinearLayout.LayoutParams(-1,0,1));
        setContentView(layout);
        manager=(SensorManager)getSystemService(SENSOR_SERVICE);rotation=manager.getDefaultSensor(Sensor.TYPE_ROTATION_VECTOR);
        try{
            File file=new File(getFilesDir(),"pointing-connection.json");
            if(file.isFile())connection=Json.read(file);
            else{
                byte[] secret=new byte[32];new SecureRandom().nextBytes(secret);
                connection=Json.object("protocol",1,"port",8788,"token",Base64.encodeToString(secret,Base64.URL_SAFE|Base64.NO_WRAP|Base64.NO_PADDING),"installation_id",UUID.randomUUID().toString());
                Json.write(file,connection);
            }
            server=new BridgeServer(connection.getString("token"),this);server.start();
            handler.post(render);
        }catch(Exception e){display.setText("Kunne ikke starte pejling: "+e.getMessage());}
    }
    @Override protected void onResume(){super.onResume();foreground=true;if(rotation!=null)manager.registerListener(this,rotation,SensorManager.SENSOR_DELAY_UI);}
    @Override protected void onPause(){foreground=false;manager.unregisterListener(this);super.onPause();}
    @Override protected void onDestroy(){handler.removeCallbacksAndMessages(null);if(server!=null)server.close();super.onDestroy();}
    @Override public synchronized void onSensorChanged(SensorEvent event){
        if(event.sensor.getType()!=Sensor.TYPE_ROTATION_VECTOR)return;
        vector=event.values.clone();sampleNanos=event.timestamp;accuracy=event.accuracy;
    }
    @Override public synchronized void onAccuracyChanged(Sensor sensor,int value){accuracy=value;}
    public synchronized JSONObject info(){return Json.object("protocol",1,"service","pointing","model",Build.MODEL,"android_sdk",Build.VERSION.SDK_INT,"rotation_vector",rotation!=null,"installation_id",connection==null?null:connection.optString("installation_id"),"camera_axis","rear_-Z");}
    public synchronized JSONObject locate(JSONObject body) throws JSONException {
        double lat=body.getDouble("latitude"),lon=body.getDouble("longitude"),height=body.optDouble("altitude_m",0);
        if(!Double.isFinite(lat)||!Double.isFinite(lon)||!Double.isFinite(height)||Math.abs(lat)>90||Math.abs(lon)>180||height < -500||height>10000)throw new IllegalArgumentException("Invalid observing location");
        latitude=lat;longitude=lon;altitude=height;hasLocation=true;
        return Json.object("location_set",true);
    }
    public synchronized JSONObject sample(){
        long now=SystemClock.elapsedRealtimeNanos();double age=sampleNanos==0?-1:(now-sampleNanos)/1e6;
        boolean fresh=foreground&&vector!=null&&age>=0&&age<=1500;
        JSONObject out=Json.object("protocol",1,"service","pointing","foreground",foreground,"fresh",fresh,"age_ms",age,"sample_elapsed_ns",sampleNanos,"accuracy",accuracy,"camera_axis","rear_-Z","wall_time_ms",System.currentTimeMillis());
        if(vector==null)return out;
        float[] matrix=new float[9],angles=new float[3];SensorManager.getRotationMatrixFromVector(matrix,vector);SensorManager.getOrientation(matrix,angles);
        double east=-matrix[2],north=-matrix[5],up=-matrix[8];
        double bearing=(Math.toDegrees(Math.atan2(east,north))+360)%360;
        Json.put(out,"back_azimuth_magnetic_deg",bearing);Json.put(out,"back_altitude_deg",Math.toDegrees(Math.asin(Math.max(-1,Math.min(1,up)))));
        Json.put(out,"pitch_deg",Math.toDegrees(angles[1]));Json.put(out,"roll_deg",Math.toDegrees(angles[2]));
        JSONArray q=new JSONArray();for(int i=0;i<Math.min(vector.length,4);i++)q.put(Float.valueOf(vector[i]));Json.put(out,"rotation_vector",q);
        Json.put(out,"heading_accuracy_deg",vector.length>4&&vector[4]>0?Math.toDegrees(vector[4]):null);
        if(hasLocation){
            GeomagneticField field=new GeomagneticField((float)latitude,(float)longitude,(float)altitude,System.currentTimeMillis());
            double declination=field.getDeclination();Json.put(out,"declination_deg",declination);Json.put(out,"back_azimuth_true_deg",(bearing+declination+360)%360);
        }
        return out;
    }
}
