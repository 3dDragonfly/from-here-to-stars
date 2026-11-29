package org.fromheretostars.camera;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.*;
import java.util.concurrent.*;
import org.json.*;

final class BridgeServer implements AutoCloseable {
    interface PreviewSource{byte[] bytes() throws Exception;}
    interface PointingSource{JSONObject info();JSONObject sample();JSONObject locate(JSONObject body) throws Exception;}
    private final byte[] authorization;
    private final CameraEngine camera;
    private final PreviewSource preview;
    private final PointingSource pointing;
    private final int port;
    private final ExecutorService workers=Executors.newFixedThreadPool(4);
    private volatile boolean running=true;
    private ServerSocket server;
    BridgeServer(String token,CameraEngine camera,PreviewSource preview){this.authorization=("Bearer "+token).getBytes(StandardCharsets.UTF_8);this.camera=camera;this.preview=preview;this.pointing=null;this.port=8787;}
    BridgeServer(String token,PointingSource source){this.authorization=("Bearer "+token).getBytes(StandardCharsets.UTF_8);this.camera=null;this.preview=null;this.pointing=source;this.port=8788;}
    void start() throws IOException {
        // ADB forwards this loopback socket over its authenticated USB/TLS link.
        // No camera or file service is exposed directly on the Wi-Fi network.
        server=new ServerSocket();server.bind(new InetSocketAddress(InetAddress.getByName("127.0.0.1"),port));
        new Thread(()->{while(running){try{Socket socket=server.accept();workers.submit(()->serve(socket));}catch(Exception e){if(running&&camera!=null)camera.notice("Connection error: "+e.getMessage());}}},"astrocam-http").start();
    }
    private static String line(InputStream in) throws IOException {
        ByteArrayOutputStream out=new ByteArrayOutputStream();int b;
        while((b=in.read())!=-1){if(b=='\n')return out.toString("US-ASCII").replace("\r","");if(out.size()>8192)throw new IOException("Header too long");out.write(b);}
        return out.size()==0?null:out.toString("US-ASCII");
    }
    private void serve(Socket socket){
        try(Socket peer=socket){peer.setSoTimeout(15000);InputStream in=new BufferedInputStream(peer.getInputStream());OutputStream out=new BufferedOutputStream(peer.getOutputStream());
            try{
                String first=line(in);if(first==null)return;String[] request=first.split(" ");if(request.length!=3)throw new IllegalArgumentException("Invalid request");
                String method=request[0],path=request[1];Map<String,String> headers=new HashMap<>();int count=0;String text;
                while((text=line(in))!=null&&!text.isEmpty()){
                    if(++count>40)throw new IllegalArgumentException("Too many headers");int split=text.indexOf(':');if(split<1)throw new IllegalArgumentException("Invalid header");
                    String key=text.substring(0,split).toLowerCase(Locale.ROOT);if(headers.put(key,text.substring(split+1).trim())!=null)throw new IllegalArgumentException("Duplicate header");
                }
                byte[] supplied=headers.getOrDefault("authorization","").getBytes(StandardCharsets.UTF_8);
                if(headers.containsKey("origin")||!MessageDigest.isEqual(supplied,authorization)){json(out,401,Json.object("error","Unauthorized"));return;}
                if(headers.containsKey("transfer-encoding"))throw new IllegalArgumentException("Chunked request bodies are unsupported");
                int length=Integer.parseInt(headers.getOrDefault("content-length","0"));if(length<0||length>16384)throw new IllegalArgumentException("Body too large");
                byte[] bytes=new byte[length];int offset=0;while(offset<length){int n=in.read(bytes,offset,length-offset);if(n<0)throw new EOFException();offset+=n;}
                JSONObject body=length==0?new JSONObject():new JSONObject(new String(bytes,StandardCharsets.UTF_8));
                if(pointing!=null){
                    if(method.equals("GET")&&path.equals("/v1/info"))json(out,200,pointing.info());
                    else if(method.equals("GET")&&path.equals("/v1/pointing"))json(out,200,pointing.sample());
                    else if(method.equals("POST")&&path.equals("/v1/location")){requireJson(headers);json(out,200,pointing.locate(body));}
                    else json(out,404,Json.object("error","Not found"));
                }
                else if(method.equals("GET")&&path.equals("/v1/info"))json(out,200,camera.info());
                else if(method.equals("GET")&&path.equals("/v1/status"))json(out,200,camera.status());
                else if(method.equals("GET")&&path.equals("/v1/preview"))binary(out,200,"image/jpeg",preview.bytes());
                else if(method.equals("POST")&&path.equals("/v1/settings")){requireJson(headers);json(out,200,camera.configure(body));}
                else if(method.equals("POST")&&path.equals("/v1/capture")){requireJson(headers);json(out,202,camera.capture(body.getString("request_id"),body.optString("purpose","science")));}
                else if(method.equals("GET")&&path.equals("/v1/captures"))json(out,200,camera.listJobs());
                else if(method.equals("GET")&&path.startsWith("/v1/captures/")){
                    String[] parts=path.split("/");
                    if(parts.length==4)json(out,200,camera.job(parts[3]));
                    else if(parts.length==6&&parts[4].equals("files"))file(out,camera.file(parts[3],parts[5]));
                    else json(out,404,Json.object("error","Not found"));
                }else json(out,404,Json.object("error","Not found"));
            }catch(IllegalStateException e){json(out,409,Json.object("error",e.getMessage()));}
             catch(IllegalArgumentException|JSONException e){json(out,400,Json.object("error",e.getMessage()));}
             catch(Exception e){json(out,500,Json.object("error",e.getClass().getSimpleName()+": "+e.getMessage()));}
            out.flush();
        }catch(Exception ignored){}
    }
    private static void requireJson(Map<String,String> headers){if(!headers.getOrDefault("content-type","").startsWith("application/json"))throw new IllegalArgumentException("Use application/json");}
    private static void head(OutputStream out,int status,String type,long length) throws IOException {
        String header="HTTP/1.1 "+status+" Response\r\nContent-Type: "+type+"\r\nContent-Length: "+length+"\r\nConnection: close\r\nCache-Control: no-store\r\n\r\n";out.write(header.getBytes(StandardCharsets.US_ASCII));
    }
    private static void json(OutputStream out,int status,JSONObject value) throws IOException {binary(out,status,"application/json; charset=utf-8",value.toString().getBytes(StandardCharsets.UTF_8));}
    private static void binary(OutputStream out,int status,String type,byte[] bytes) throws IOException {head(out,status,type,bytes.length);out.write(bytes);}
    private static void file(OutputStream out,File path) throws IOException {
        head(out,200,"application/octet-stream",path.length());try(FileInputStream in=new FileInputStream(path)){byte[] buffer=new byte[65536];int n;while((n=in.read(buffer))!=-1)out.write(buffer,0,n);}
    }
    public void close(){running=false;try{if(server!=null)server.close();}catch(IOException ignored){}workers.shutdownNow();}
}
