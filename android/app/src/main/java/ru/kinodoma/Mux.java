package ru.kinodoma;

import android.media.MediaCodec;
import android.media.MediaExtractor;
import android.media.MediaFormat;
import android.media.MediaMuxer;

import java.nio.ByteBuffer;

/** Puts a picture file and a sound file together into one MP4 without re-encoding (YouTube gives them separately). */
public final class Mux {
    /** One join at a time (Python holds a lock): how far it is, in milliseconds, and the wish to stop it. */
    public static volatile long pos = 0;
    public static volatile boolean stop = false;

    private static int pick(MediaExtractor x, String kind) {
        for (int i = 0; i < x.getTrackCount(); i++) {
            String m = x.getTrackFormat(i).getString(MediaFormat.KEY_MIME);
            if (m != null && m.startsWith(kind)) { x.selectTrack(i); return i; }
        }
        throw new IllegalStateException("no " + kind + " track");
    }

    /** Returns the length of the shorter track in milliseconds: the caller compares it with the length of the film. */
    public static long join(String video, String audio, String out) throws Exception {
        MediaExtractor v = new MediaExtractor(), a = new MediaExtractor();
        MediaMuxer m = null;
        pos = 0;
        stop = false;
        try {
            v.setDataSource(video);
            a.setDataSource(audio);
            MediaFormat vf = v.getTrackFormat(pick(v, "video/")), af = a.getTrackFormat(pick(a, "audio/"));
            m = new MediaMuxer(out, MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4);
            int vo = m.addTrack(vf), ao = m.addTrack(af);
            m.start();
            int size = 4 << 20;
            if (vf.containsKey(MediaFormat.KEY_MAX_INPUT_SIZE)) size = Math.max(size, vf.getInteger(MediaFormat.KEY_MAX_INPUT_SIZE));
            ByteBuffer buf = ByteBuffer.allocateDirect(size);
            MediaCodec.BufferInfo bi = new MediaCodec.BufferInfo();
            // pieces of a live-style stream start at any clock value: both tracks are moved to zero
            long v0 = v.getSampleTime(), a0 = a.getSampleTime(), ve = 0, ae = 0;
            if (v0 < 1000000) v0 = 0;
            if (a0 < 1000000) a0 = 0;
            while (true) {
                long vt = v.getSampleTime(), at = a.getSampleTime();
                if (vt < 0 && at < 0) break;
                if (stop) throw new InterruptedException("stopped");
                boolean pic = at < 0 || vt >= 0 && vt - v0 <= at - a0;
                MediaExtractor x = pic ? v : a;
                int n = x.readSampleData(buf, 0);
                if (n < 0) { x.advance(); continue; }
                long t = Math.max(0, pic ? vt - v0 : at - a0);
                bi.set(0, n, t, (x.getSampleFlags() & MediaExtractor.SAMPLE_FLAG_SYNC) != 0 ? MediaCodec.BUFFER_FLAG_KEY_FRAME : 0);
                m.writeSampleData(pic ? vo : ao, buf, bi);
                if (pic) pos = (ve = Math.max(ve, t)) / 1000; else ae = Math.max(ae, t);
                x.advance();
            }
            m.stop();
            return Math.min(ve, ae) / 1000;
        } finally {
            v.release();
            a.release();
            if (m != null) try { m.release(); } catch (Exception ignored) {}
        }
    }
}
