package org.fromheretostars.camera;

import org.json.*;
import java.io.*;
import java.security.MessageDigest;

final class Json {
    static JSONObject object(Object... pairs) {
        JSONObject out=new JSONObject();
        for(int i=0;i<pairs.length;i+=2)put(out,String.valueOf(pairs[i]),pairs[i+1]);
        return out;
    }
    static void put(JSONObject out,String key,Object value) {
        try {out.put(key,value==null?JSONObject.NULL:value);} catch(JSONException e){throw new IllegalArgumentException(e);}
    }
    static JSONObject copy(JSONObject value) {
        try{return new JSONObject(value.toString());}catch(JSONException e){throw new IllegalStateException(e);}
    }
    static void write(File target,JSONObject value) throws IOException {
        File tmp=new File(target.getParentFile(),target.getName()+".tmp");
        try(FileOutputStream out=new FileOutputStream(tmp)){
            out.write(value.toString().getBytes("UTF-8"));out.getFD().sync();
        }
        if(!tmp.renameTo(target))throw new IOException("Could not publish "+target.getName());
    }
    static JSONObject read(File path) throws IOException,JSONException {
        try(FileInputStream in=new FileInputStream(path);ByteArrayOutputStream out=new ByteArrayOutputStream()){
            byte[] buffer=new byte[8192];int n;while((n=in.read(buffer))!=-1)out.write(buffer,0,n);
            return new JSONObject(out.toString("UTF-8"));
        }
    }
    static String hex(byte[] bytes){StringBuilder out=new StringBuilder();for(byte b:bytes)out.append(String.format(java.util.Locale.US,"%02x",b&255));return out.toString();}
    static String digest(File path) throws Exception {
        MessageDigest md=MessageDigest.getInstance("SHA-256");
        try(FileInputStream in=new FileInputStream(path)){byte[] buffer=new byte[65536];int n;while((n=in.read(buffer))!=-1)md.update(buffer,0,n);}
        return hex(md.digest());
    }
}
