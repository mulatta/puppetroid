package voip;

import android.app.Activity;
import android.content.ComponentName;
import android.content.Intent;
import android.media.AudioAttributes;
import android.media.AudioFormat;
import android.media.AudioManager;
import android.media.AudioTrack;
import android.net.Uri;
import android.os.Bundle;
import android.telecom.DisconnectCause;
import android.telecom.PhoneAccount;
import android.telecom.PhoneAccountHandle;
import android.telecom.TelecomManager;
import android.util.Log;

public final class Go extends Activity {
    private static AudioTrack voice;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        act(getIntent().getStringExtra("do"));
    }

    @Override
    protected void onNewIntent(Intent intent) {
        act(intent.getStringExtra("do"));
    }

    private void act(String what) {
        Log.i("voiptest", "do " + what);
        AudioManager audio = getSystemService(AudioManager.class);
        switch (what) {
            case "ring":
                ring(false);
                break;
            case "ring_hidden":
                ring(true);
                break;
            case "answer":
                Service.last.setActive();
                break;
            case "end":
                Service.last.setDisconnected(new DisconnectCause(DisconnectCause.LOCAL));
                Service.last.destroy();
                break;
            case "talk":
                audio.setMode(AudioManager.MODE_IN_COMMUNICATION);
                voice = voice();
                voice.play();
                break;
            case "hush":
                voice.release();
                audio.setMode(AudioManager.MODE_NORMAL);
                break;
            default:
                throw new IllegalArgumentException(what);
        }
    }

    private void ring(boolean hidden) {
        TelecomManager telecom = getSystemService(TelecomManager.class);
        PhoneAccountHandle handle = new PhoneAccountHandle(new ComponentName(this, Service.class), "voip");
        Bundle account = new Bundle();
        account.putBoolean(PhoneAccount.EXTRA_ADD_SELF_MANAGED_CALLS_TO_INCALLSERVICE, !hidden);
        telecom.registerPhoneAccount(PhoneAccount.builder(handle, "voip")
                .setCapabilities(PhoneAccount.CAPABILITY_SELF_MANAGED).setExtras(account).build());
        Bundle extras = new Bundle();
        extras.putParcelable(TelecomManager.EXTRA_INCOMING_CALL_ADDRESS, Uri.parse("sip:friend@example.com"));
        telecom.addNewIncomingCall(handle, extras);
    }

    private static AudioTrack voice() {
        short[] tone = new short[16000];
        for (int i = 0; i < tone.length; i++) {
            tone[i] = (short) (8000 * Math.sin(2 * Math.PI * 440 * i / 16000));
        }
        AudioTrack track = new AudioTrack.Builder()
                .setAudioAttributes(new AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION).build())
                .setAudioFormat(new AudioFormat.Builder().setSampleRate(16000)
                        .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                        .setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build())
                .setTransferMode(AudioTrack.MODE_STATIC)
                .setBufferSizeInBytes(tone.length * 2)
                .build();
        track.write(tone, 0, tone.length);
        track.setLoopPoints(0, tone.length, -1);
        return track;
    }
}
