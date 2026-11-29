package org.fromheretostars.camera;

import android.Manifest;
import android.app.Activity;
import android.content.Context;
import android.content.pm.PackageManager;
import android.graphics.ImageFormat;
import android.graphics.SurfaceTexture;
import android.hardware.camera2.*;
import android.hardware.camera2.params.StreamConfigurationMap;
import android.media.*;
import android.os.*;
import android.util.Range;
import android.util.Size;
import android.view.*;
import java.io.*;
import java.nio.ByteBuffer;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicReference;
import org.json.*;

final class CameraEngine {
    interface Listener{void changed(String text);}
    private final Activity owner;
    private final TextureView texture;
    private final Listener listener;
    private final String installation;
    private final HandlerThread thread=new HandlerThread("astrocam-camera");
    private final Handler handler;
    private final Object lock=new Object();
    private final File root,journal;
    private final LinkedHashMap<String,JSONObject> jobs=new LinkedHashMap<>();
    private CameraDevice device;
    private CameraCaptureSession session;
    private CameraCharacteristics characteristics;
    private String cameraId;
    private Surface surface;
    private ImageReader jpegReader,rawReader;
    private volatile String state="Camera permission required";
    private volatile boolean ready=false,opening=false;
    private boolean rawSupported=false,manualSensor=false,manualFocus=false;
    private Range<Integer> isoRange;
    private Range<Long> exposureRange;
    private float maxFocus=0,aperture=1.5f,focus=0;
    private int iso=800;
    private long exposureNs=1000000000L,revision=1,appliedRevision=0;
    private JSONObject metadata=new JSONObject(),capabilities=new JSONObject();
    private Size rawSize,jpegSize,previewSize;
    private Shot active;
    private static final class Shot {
        String id;JSONObject record;TotalCaptureResult result;Image rawImage;byte[] jpeg;long jpegTimestamp;int sequence;
    }
    CameraEngine(Activity owner,TextureView texture,String installation,Listener listener) throws Exception {
        this.owner=owner;this.texture=texture;this.installation=installation;this.listener=listener;
        root=new File(owner.getFilesDir(),"captures");if(!root.isDirectory()&&!root.mkdirs())throw new IOException("Cannot create capture storage");
        journal=new File(owner.getFilesDir(),"jobs.json");
        if(journal.isFile()){
            JSONObject stored=Json.read(journal);JSONArray list=stored.optJSONArray("jobs");
            if(list!=null)for(int i=0;i<list.length();i++){
                JSONObject job=list.getJSONObject(i);String status=job.optString("status");
                if(status.equals("capturing")){Json.put(job,"status","interrupted");Json.put(job,"error","App restarted; uncertain capture is not repeated");}
                jobs.put(job.getString("id"),job);
            }
        }
        thread.start();handler=new Handler(thread.getLooper());selectCamera();saveJobs();
    }
    void notice(String text){state=text;listener.changed(text);}
    boolean isReady(){return ready;}
    private static boolean contains(int[] values,int value){if(values!=null)for(int item:values)if(item==value)return true;return false;}
    private void selectCamera() throws Exception {
        CameraManager manager=(CameraManager)owner.getSystemService(Context.CAMERA_SERVICE);int best=-1;
        for(String id:manager.getCameraIdList()){
            CameraCharacteristics c=manager.getCameraCharacteristics(id);
            if(!Integer.valueOf(CameraCharacteristics.LENS_FACING_BACK).equals(c.get(CameraCharacteristics.LENS_FACING)))continue;
            int[] modes=c.get(CameraCharacteristics.REQUEST_AVAILABLE_CAPABILITIES);int score=contains(modes,CameraCharacteristics.REQUEST_AVAILABLE_CAPABILITIES_RAW)?100:0;
            float[] apertures=c.get(CameraCharacteristics.LENS_INFO_AVAILABLE_APERTURES);
            if(apertures!=null)for(float a:apertures)if(a<=1.8f){score+=30;break;}
            if(id.equals("0"))score+=5;
            if(score>best){best=score;cameraId=id;characteristics=c;}
        }
        if(characteristics==null)throw new IllegalStateException("No rear camera");
        int[] modes=characteristics.get(CameraCharacteristics.REQUEST_AVAILABLE_CAPABILITIES);
        rawSupported=contains(modes,CameraCharacteristics.REQUEST_AVAILABLE_CAPABILITIES_RAW);
        manualSensor=contains(modes,CameraCharacteristics.REQUEST_AVAILABLE_CAPABILITIES_MANUAL_SENSOR);
        Float minimum=characteristics.get(CameraCharacteristics.LENS_INFO_MINIMUM_FOCUS_DISTANCE);maxFocus=minimum==null?0:minimum;
        manualFocus=maxFocus>0&&contains(characteristics.get(CameraCharacteristics.CONTROL_AF_AVAILABLE_MODES),CaptureRequest.CONTROL_AF_MODE_OFF);
        isoRange=characteristics.get(CameraCharacteristics.SENSOR_INFO_SENSITIVITY_RANGE);
        exposureRange=characteristics.get(CameraCharacteristics.SENSOR_INFO_EXPOSURE_TIME_RANGE);
        if(isoRange!=null)iso=isoRange.clamp(800);
        if(exposureRange!=null)exposureNs=exposureRange.clamp(1000000000L);
        float[] apertures=characteristics.get(CameraCharacteristics.LENS_INFO_AVAILABLE_APERTURES);
        JSONArray apertureList=new JSONArray();if(apertures!=null){aperture=apertures[0];for(float a:apertures){apertureList.put(a);aperture=Math.min(aperture,a);}}
        StreamConfigurationMap map=characteristics.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
        jpegSize=largest(map.getOutputSizes(ImageFormat.JPEG));
        if(rawSupported)rawSize=largest(map.getOutputSizes(ImageFormat.RAW_SENSOR));
        previewSize=choosePreview(map.getOutputSizes(SurfaceTexture.class));
        capabilities=Json.object("protocol",1,"installation_id",installation,"model",Build.MODEL,"manufacturer",Build.MANUFACTURER,"android_sdk",Build.VERSION.SDK_INT,
            "camera_id",cameraId,"raw_supported",rawSupported,"manual_sensor",manualSensor,"manual_focus",manualFocus,
            "focus_units",Integer.valueOf(0).equals(characteristics.get(CameraCharacteristics.LENS_INFO_FOCUS_DISTANCE_CALIBRATION))?"camera_units":"diopters",
            "focus_max_diopters",maxFocus,"focus_distance_calibration",characteristics.get(CameraCharacteristics.LENS_INFO_FOCUS_DISTANCE_CALIBRATION),
            "iso_min",isoRange==null?null:isoRange.getLower(),"iso_max",isoRange==null?null:isoRange.getUpper(),
            "exposure_min_ns",exposureRange==null?null:exposureRange.getLower(),"exposure_max_ns",exposureRange==null?null:exposureRange.getUpper(),
            "apertures",apertureList,"jpeg_width",jpegSize.getWidth(),"jpeg_height",jpegSize.getHeight(),
            "raw_width",rawSize==null?null:rawSize.getWidth(),"raw_height",rawSize==null?null:rawSize.getHeight());
    }
    private static Size largest(Size[] sizes){if(sizes==null||sizes.length==0)throw new IllegalStateException("Image format unavailable");return Collections.max(Arrays.asList(sizes),(a,b)->Long.compare((long)a.getWidth()*a.getHeight(),(long)b.getWidth()*b.getHeight()));}
    private static Size choosePreview(Size[] sizes){Size best=sizes[0];for(Size size:sizes)if(size.getWidth()<=1280&&size.getHeight()<=960&&Math.abs((double)size.getWidth()/size.getHeight()-4./3)<.02){if(best.getWidth()>1280||(long)size.getWidth()*size.getHeight()>(long)best.getWidth()*best.getHeight())best=size;}return best;}
    JSONObject info(){synchronized(lock){return Json.copy(capabilities);}}
    JSONObject status(){synchronized(lock){return Json.object("protocol",1,"camera_ready",ready,"state",state,"capturing",active!=null,
        "settings",settings(),"revision",revision,"applied_revision",appliedRevision,"metadata",Json.copy(metadata));}}
    private JSONObject settings(){return Json.object("iso",iso,"exposure_ns",exposureNs,"focus_diopters",focus,"aperture",aperture);}
    private <T> T onCamera(Callable<T> task) throws Exception {
        FutureTask<T> future=new FutureTask<>(task);handler.post(future);
        try{return future.get(15,TimeUnit.SECONDS);}catch(ExecutionException e){Throwable cause=e.getCause();if(cause instanceof Exception)throw (Exception)cause;throw new IllegalStateException(cause);}
    }
    void openCamera(){handler.post(()->{
        if(device!=null||opening)return;
        if(owner.checkSelfPermission(Manifest.permission.CAMERA)!=PackageManager.PERMISSION_GRANTED){notice("Camera permission required");return;}
        if(!texture.isAvailable()){notice("Preview surface unavailable");return;}
        try{selectCamera();opening=true;notice("Opening camera");CameraManager manager=(CameraManager)owner.getSystemService(Context.CAMERA_SERVICE);
            manager.openCamera(cameraId,new CameraDevice.StateCallback(){
                public void onOpened(CameraDevice camera){opening=false;device=camera;createSession();}
                public void onDisconnected(CameraDevice camera){camera.close();device=null;ready=false;failActive("Camera disconnected");notice("Camera disconnected");}
                public void onError(CameraDevice camera,int error){camera.close();device=null;opening=false;ready=false;failActive("Camera error "+error);notice("Camera error "+error);}
            },handler);
        }catch(Exception e){opening=false;notice("Cannot open camera: "+e.getMessage());}
    });}
    private void createSession(){
        try{
            SurfaceTexture buffer=texture.getSurfaceTexture();buffer.setDefaultBufferSize(previewSize.getWidth(),previewSize.getHeight());surface=new Surface(buffer);
            jpegReader=ImageReader.newInstance(jpegSize.getWidth(),jpegSize.getHeight(),ImageFormat.JPEG,2);
            jpegReader.setOnImageAvailableListener(reader->{Image image=reader.acquireNextImage();if(image==null)return;
                try{if(active==null)return;ByteBuffer bytes=image.getPlanes()[0].getBuffer();byte[] jpeg=new byte[bytes.remaining()];bytes.get(jpeg);active.jpeg=jpeg;active.jpegTimestamp=image.getTimestamp();finishIfReady();}
                catch(Exception e){failActive("JPEG failed: "+e.getMessage());}finally{image.close();}},handler);
            List<Surface> outputs=new ArrayList<>();outputs.add(surface);outputs.add(jpegReader.getSurface());
            if(rawSupported){rawReader=ImageReader.newInstance(rawSize.getWidth(),rawSize.getHeight(),ImageFormat.RAW_SENSOR,2);
                rawReader.setOnImageAvailableListener(reader->{Image image=reader.acquireNextImage();if(image==null)return;
                    if(active==null){image.close();return;}if(active.rawImage!=null){image.close();failActive("Unexpected second RAW image");return;}
                    active.rawImage=image;finishIfReady();},handler);outputs.add(rawReader.getSurface());}
            device.createCaptureSession(outputs,new CameraCaptureSession.StateCallback(){
                public void onConfigured(CameraCaptureSession configured){session=configured;ready=true;notice("Camera ready");try{repeatPreview();}catch(Exception e){ready=false;notice("Preview failed: "+e.getMessage());}}
                public void onConfigureFailed(CameraCaptureSession failed){ready=false;notice("Camera cannot combine preview, JPEG and RAW at these sizes");}
            },handler);
        }catch(Exception e){ready=false;notice("Session failed: "+e.getMessage());}
    }
    private int orientation(){int rotation=owner.getWindowManager().getDefaultDisplay().getRotation();int degrees=rotation==Surface.ROTATION_90?90:rotation==Surface.ROTATION_180?180:rotation==Surface.ROTATION_270?270:0;Integer sensor=characteristics.get(CameraCharacteristics.SENSOR_ORIENTATION);return ((sensor==null?90:sensor)-degrees+360)%360;}
    private void configureRequest(CaptureRequest.Builder builder,boolean still){
        builder.set(CaptureRequest.CONTROL_MODE,CaptureRequest.CONTROL_MODE_AUTO);
        builder.set(CaptureRequest.CONTROL_AF_MODE,CaptureRequest.CONTROL_AF_MODE_OFF);
        builder.set(CaptureRequest.CONTROL_AE_MODE,CaptureRequest.CONTROL_AE_MODE_OFF);
        builder.set(CaptureRequest.CONTROL_AWB_MODE,CaptureRequest.CONTROL_AWB_MODE_AUTO);
        builder.set(CaptureRequest.FLASH_MODE,CaptureRequest.FLASH_MODE_OFF);
        long shutter=still?exposureNs:Math.min(exposureNs,250000000L);
        builder.set(CaptureRequest.SENSOR_EXPOSURE_TIME,shutter);
        builder.set(CaptureRequest.SENSOR_SENSITIVITY,iso);
        Long maxFrame=characteristics.get(CameraCharacteristics.SENSOR_INFO_MAX_FRAME_DURATION);
        long frame=Math.max(shutter,33333333L);if(maxFrame!=null)frame=Math.min(frame,maxFrame);
        builder.set(CaptureRequest.SENSOR_FRAME_DURATION,frame);
        if(manualFocus)builder.set(CaptureRequest.LENS_FOCUS_DISTANCE,focus);
        builder.set(CaptureRequest.LENS_APERTURE,aperture);
        builder.set(CaptureRequest.LENS_OPTICAL_STABILIZATION_MODE,CaptureRequest.LENS_OPTICAL_STABILIZATION_MODE_OFF);
        builder.set(CaptureRequest.CONTROL_VIDEO_STABILIZATION_MODE,CaptureRequest.CONTROL_VIDEO_STABILIZATION_MODE_OFF);
        if(still){builder.set(CaptureRequest.JPEG_ORIENTATION,orientation());builder.set(CaptureRequest.JPEG_QUALITY,(byte)95);}
    }
    private void repeatPreview() throws CameraAccessException {
        if(session==null||device==null)return;
        CaptureRequest.Builder builder=device.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW);builder.addTarget(surface);configureRequest(builder,false);builder.setTag(Long.valueOf(revision));
        session.setRepeatingRequest(builder.build(),callback,handler);
    }
    private final CameraCaptureSession.CaptureCallback callback=new CameraCaptureSession.CaptureCallback(){
        @Override public void onCaptureCompleted(CameraCaptureSession captureSession,CaptureRequest request,TotalCaptureResult result){
            Object tag=request.getTag();JSONObject actual=resultMetadata(result);
            if(tag instanceof Long){synchronized(lock){metadata=actual;appliedRevision=(Long)tag;}}
            else if(active!=null&&active.id.equals(tag)){active.result=result;finishIfReady();}
        }
        @Override public void onCaptureFailed(CameraCaptureSession captureSession,CaptureRequest request,CaptureFailure failure){if(active!=null&&active.id.equals(request.getTag()))failActive("Capture failed: "+failure.getReason());}
    };
    private static JSONObject resultMetadata(CaptureResult result){return Json.object("focus_diopters",result.get(CaptureResult.LENS_FOCUS_DISTANCE),"lens_state",result.get(CaptureResult.LENS_STATE),"af_state",result.get(CaptureResult.CONTROL_AF_STATE),
        "iso",result.get(CaptureResult.SENSOR_SENSITIVITY),"exposure_ns",result.get(CaptureResult.SENSOR_EXPOSURE_TIME),"aperture",result.get(CaptureResult.LENS_APERTURE),"sensor_timestamp_ns",result.get(CaptureResult.SENSOR_TIMESTAMP));}
    JSONObject configure(JSONObject values) throws Exception {
        return onCamera(()->{if(!ready||session==null)throw new IllegalStateException("Camera not ready");if(active!=null)throw new IllegalStateException("Capture in progress");
            for(Iterator<String> keys=values.keys();keys.hasNext();){String key=keys.next();if(!Arrays.asList("iso","exposure_ns","focus_diopters","aperture").contains(key))throw new IllegalArgumentException("Unknown setting: "+key);}
            int newIso=values.has("iso")?values.getInt("iso"):iso;long newExposure=values.has("exposure_ns")?values.getLong("exposure_ns"):exposureNs;
            double newFocus=values.has("focus_diopters")?values.getDouble("focus_diopters"):focus;double newAperture=values.has("aperture")?values.getDouble("aperture"):aperture;
            if(!manualSensor||isoRange==null||exposureRange==null)throw new IllegalStateException("Manual exposure is not available");
            if(!isoRange.contains(newIso)||!exposureRange.contains(newExposure))throw new IllegalArgumentException("Exposure or ISO outside camera range");
            if(!Double.isFinite(newFocus)||newFocus<0||newFocus>maxFocus||!manualFocus)throw new IllegalArgumentException("Focus outside camera range or unsupported");
            boolean found=false;float[] allowed=characteristics.get(CameraCharacteristics.LENS_INFO_AVAILABLE_APERTURES);if(allowed!=null)for(float a:allowed)if(Math.abs(a-newAperture)<.01)found=true;
            if(!found)throw new IllegalArgumentException("Aperture unavailable");
            synchronized(lock){iso=newIso;exposureNs=newExposure;focus=(float)newFocus;aperture=(float)newAperture;revision++;}
            repeatPreview();return Json.object("revision",revision,"settings",settings());});
    }
    JSONObject capture(String id,String purpose) throws Exception {
        if(!purpose.equals("science")&&!purpose.equals("focus"))throw new IllegalArgumentException("Unknown capture purpose");
        if(!id.matches("[A-Za-z0-9_-]{1,96}"))throw new IllegalArgumentException("Invalid request ID");
        return onCamera(()->{
            synchronized(lock){if(jobs.containsKey(id))return Json.copy(jobs.get(id));}
            if(!ready||session==null)throw new IllegalStateException("Camera not ready");if(active!=null)throw new IllegalStateException("Capture in progress");
            if(!rawSupported)throw new IllegalStateException("This rear camera does not support RAW capture");
            if(root.getUsableSpace()<(long)rawSize.getWidth()*rawSize.getHeight()*3+20000000)throw new IllegalStateException("Phone storage is nearly full");
            File folder=new File(root,id);if(!folder.mkdir())throw new IllegalStateException("Capture ID already exists on disk");
            Shot shot=new Shot();shot.id=id;shot.record=Json.object("id",id,"purpose",purpose,"status","capturing","requested_settings",settings(),"revision",revision,"created_ms",System.currentTimeMillis());
            synchronized(lock){active=shot;jobs.put(id,shot.record);saveJobs();}
            try{
                session.stopRepeating();CaptureRequest.Builder builder=device.createCaptureRequest(CameraDevice.TEMPLATE_STILL_CAPTURE);
                configureRequest(builder,true);builder.addTarget(jpegReader.getSurface());builder.addTarget(rawReader.getSurface());builder.setTag(id);
                shot.sequence=session.capture(builder.build(),callback,handler);notice("Exposing "+(exposureNs/1e9)+" s");
                handler.postDelayed(()->{if(active==shot)failActive("Capture timed out; shutter is not repeated");},Math.max(30000,exposureNs/1000000*2+20000));
            }catch(Exception e){failActive("Capture request failed: "+e.getMessage());throw e;}
            return Json.copy(shot.record);
        });
    }
    private void finishIfReady(){
        Shot shot=active;if(shot==null||shot.result==null||shot.rawImage==null||shot.jpeg==null)return;
        try{
            Long timestamp=shot.result.get(CaptureResult.SENSOR_TIMESTAMP);
            if(timestamp==null||shot.rawImage.getTimestamp()!=timestamp||shot.jpegTimestamp!=timestamp)throw new IOException("Image/result timestamps do not match");
            File folder=new File(root,shot.id),jpeg=new File(folder,"image.jpg"),dng=new File(folder,"image.dng");
            File jpegTmp=new File(folder,"image.jpg.partial");try(FileOutputStream out=new FileOutputStream(jpegTmp)){out.write(shot.jpeg);out.getFD().sync();}if(!jpegTmp.renameTo(jpeg))throw new IOException("JPEG publication failed");
            File rawTmp=new File(folder,"image.dng.partial");
            try(DngCreator creator=new DngCreator(characteristics,shot.result);FileOutputStream out=new FileOutputStream(rawTmp)){
                int angle=orientation();creator.setOrientation(angle==90?6:angle==180?3:angle==270?8:1);creator.setDescription("From Here to Stars Camera2 RAW; unmodified sensor samples");creator.writeImage(out,shot.rawImage);out.getFD().sync();
            }
            if(!rawTmp.renameTo(dng))throw new IOException("RAW publication failed");
            JSONArray files=new JSONArray();files.put(Json.object("name","image.jpg","kind","jpeg","bytes",jpeg.length(),"sha256",Json.digest(jpeg)));files.put(Json.object("name","image.dng","kind","raw","bytes",dng.length(),"sha256",Json.digest(dng)));
            synchronized(lock){Json.put(shot.record,"files",files);Json.put(shot.record,"metadata",resultMetadata(shot.result));Json.put(shot.record,"status","complete");saveJobs();}
            releaseShot();notice("Capture saved: JPEG + RAW");repeatPreview();
        }catch(Exception e){failActive("Saving capture failed: "+e.getMessage());}
    }
    private void releaseShot(){synchronized(lock){if(active!=null&&active.rawImage!=null)active.rawImage.close();active=null;}}
    private void failActive(String error){
        synchronized(lock){if(active==null)return;Json.put(active.record,"status","error");Json.put(active.record,"error",error);try{saveJobs();}catch(Exception ignored){}}
        releaseShot();notice(error);try{if(ready)repeatPreview();}catch(Exception ignored){}
    }
    private void saveJobs() throws Exception {
        while(jobs.size()>128){String first=jobs.keySet().iterator().next();jobs.remove(first);}
        JSONArray list=new JSONArray();for(JSONObject record:jobs.values())list.put(record);Json.write(journal,Json.object("jobs",list));
    }
    JSONObject listJobs(){synchronized(lock){JSONArray list=new JSONArray();for(JSONObject record:jobs.values())list.put(Json.copy(record));return Json.object("captures",list);}}
    JSONObject job(String id){synchronized(lock){JSONObject value=jobs.get(id);if(value==null)throw new IllegalArgumentException("Unknown capture ID");return Json.copy(value);}}
    File file(String id,String name) throws IOException {
        JSONObject record=job(id);if(!record.optString("status").equals("complete"))throw new IllegalStateException("Capture is not complete");
        if(!name.equals("image.jpg")&&!name.equals("image.dng"))throw new IllegalArgumentException("Unknown file");
        File file=new File(new File(root,id),name);if(!file.getCanonicalPath().startsWith(root.getCanonicalPath()+File.separator)||!file.isFile())throw new IOException("Capture file unavailable");return file;
    }
    void closeCamera(String reason){handler.post(()->{
        ready=false;opening=false;failActive(reason);
        if(session!=null){session.close();session=null;}if(device!=null){device.close();device=null;}
        if(jpegReader!=null){jpegReader.close();jpegReader=null;}if(rawReader!=null){rawReader.close();rawReader=null;}if(surface!=null){surface.release();surface=null;}notice(reason);
    });}
    void shutdown(){closeCamera("Camera app closed");handler.post(()->thread.quitSafely());}
}
