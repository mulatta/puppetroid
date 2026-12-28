package puppetroid.testapp;

import android.app.Activity;
import android.content.ComponentName;
import android.content.Intent;
import android.media.AudioAttributes;
import android.media.AudioFormat;
import android.media.AudioManager;
import android.media.AudioTrack;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.telecom.DisconnectCause;
import android.telecom.PhoneAccount;
import android.telecom.PhoneAccountHandle;
import android.telecom.TelecomManager;
import android.util.Log;

public final class Voip extends Activity {
    private static final int RATE = 16000;
    private static AudioTrack voice;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        run(getIntent());
    }

    @Override
    protected void onNewIntent(Intent intent) {
        run(intent);
    }

    private void run(Intent intent) {
        String what = intent.getStringExtra("do");
        Log.i(Pose.TAG, "voip " + what);
        AudioManager audio = getSystemService(AudioManager.class);
        TelecomManager telecom = getSystemService(TelecomManager.class);
        switch (what) {
            case "register":
                telecom.registerPhoneAccount(PhoneAccount.builder(account("second"), "second")
                        .setCapabilities(PhoneAccount.CAPABILITY_CALL_PROVIDER)
                        .setSupportedUriSchemes(intent.getStringArrayListExtra("schemes"))
                        .build());
                break;
            case "ring":
                ring(telecom, account("listed"), true);
                break;
            case "ring_hidden":
                ring(telecom, account("hidden"), false);
                break;
            case "ring_second":
                Bundle extras = new Bundle();
                extras.putParcelable(TelecomManager.EXTRA_INCOMING_CALL_ADDRESS, Uri.parse("tel:5550122"));
                telecom.addNewIncomingCall(account("second"), extras);
                break;
            case "dial":
                telecom.placeCall(Uri.fromParts("tel", intent.getStringExtra("number"), null), null);
                break;
            case "answer":
                VoipService.last.setActive();
                break;
            case "end":
                VoipService.last.setDisconnected(new DisconnectCause(DisconnectCause.LOCAL));
                VoipService.last.destroy();
                break;
            case "talk":
                audio.setMode(AudioManager.MODE_IN_COMMUNICATION);
                play();
                break;
            case "hush":
                stop();
                audio.setMode(AudioManager.MODE_NORMAL);
                break;
            case "play":
                new Handler(Looper.getMainLooper()).postDelayed(Voip::play, intent.getIntExtra("after", 0));
                break;
            case "stop":
                stop();
                break;
            default:
                throw new IllegalArgumentException(what);
        }
    }

    private PhoneAccountHandle account(String id) {
        return new PhoneAccountHandle(new ComponentName(this, VoipService.class), id);
    }

    private static void ring(TelecomManager telecom, PhoneAccountHandle account, boolean listed) {
        Bundle extras = new Bundle();
        extras.putBoolean(PhoneAccount.EXTRA_ADD_SELF_MANAGED_CALLS_TO_INCALLSERVICE, listed);
        telecom.registerPhoneAccount(PhoneAccount.builder(account, account.getId())
                .setCapabilities(PhoneAccount.CAPABILITY_SELF_MANAGED)
                .setExtras(extras)
                .build());
        Bundle call = new Bundle();
        call.putParcelable(TelecomManager.EXTRA_INCOMING_CALL_ADDRESS, Uri.parse("sip:friend@example.com"));
        telecom.addNewIncomingCall(account, call);
    }

    private static void play() {
        short[] tone = new short[RATE];
        for (int i = 0; i < tone.length; i++) {
            tone[i] = (short) (8000 * Math.sin(2 * Math.PI * 440 * i / RATE));
        }
        voice = new AudioTrack.Builder()
                .setAudioAttributes(new AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION)
                        .build())
                .setAudioFormat(new AudioFormat.Builder()
                        .setSampleRate(RATE)
                        .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                        .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                        .build())
                .setTransferMode(AudioTrack.MODE_STATIC)
                .setBufferSizeInBytes(tone.length * 2)
                .build();
        voice.write(tone, 0, tone.length);
        voice.setLoopPoints(0, tone.length, -1);
        voice.play();
    }

    private static void stop() {
        voice.release();
        voice = null;
    }
}
