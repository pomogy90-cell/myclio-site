package com.klio.salon.client.preview;
import android.Manifest;
import android.app.Application;
import android.app.Notification;
import android.app.NotificationManager;
import com.google.firebase.messaging.RemoteMessage;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Config;
import static org.junit.Assert.*;
import static org.robolectric.Shadows.shadowOf;
@RunWith(RobolectricTestRunner.class)
@Config(sdk=33)
public class ClientPushTest {
    private static final String A="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
    private static final String B="bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";
    private RemoteMessage msg(String role,String binding,String kind,String open,String event,long exp){
        return new RemoteMessage.Builder("fixture").addData("role",role).addData("binding",binding).addData("kind",kind).addData("open",open).addData("event_id",event).addData("expires",Long.toString(exp)).build();
    }
    @Test public void backgroundClientOnlyAndDeduplicated(){
        Application app=RuntimeEnvironment.getApplication();shadowOf(app).grantPermissions(Manifest.permission.POST_NOTIFICATIONS);
        ClientPushService.bind(app,A);
        ClientPushService s=Robolectric.buildService(ClientPushService.class).create().get();NotificationManager nm=s.getSystemService(NotificationManager.class);
        long now=System.currentTimeMillis()/1000L;
        s.onMessageReceived(msg("owner",A,"event","account","event:1",now+60));
        s.onMessageReceived(msg("client",B,"event","account","event:1",now+60));
        s.onMessageReceived(msg("client",A,"call","account","event:1",now+60));
        s.onMessageReceived(msg("client",A,"event","comms","event:1",now+60));
        s.onMessageReceived(msg("client",A,"event","account","event:1",now-1));
        assertEquals(0,shadowOf(nm).getAllNotifications().size());
        s.onMessageReceived(msg("client",A,"event","account","event:1",now+60));
        Notification n=shadowOf(nm).getNotification("event:1",19);assertNotNull(n);
        assertEquals("klio_client_booking_v18",n.getChannelId());
        assertEquals("account",shadowOf(n.contentIntent).getSavedIntent().getStringExtra("open"));
        nm.cancel("event:1",19);s.onMessageReceived(msg("client",A,"event","account","event:1",now+60));
        assertNull(shadowOf(nm).getNotification("event:1",19));
        shadowOf(app).denyPermissions(Manifest.permission.POST_NOTIFICATIONS);
        s.onMessageReceived(msg("client",A,"event","account","event:2",now+60));assertNull(shadowOf(nm).getNotification("event:2",19));
        shadowOf(app).grantPermissions(Manifest.permission.POST_NOTIFICATIONS);
        ClientPushService.bind(app,B);
        s.onMessageReceived(msg("client",A,"event","account","event:3",now+60));assertNull(shadowOf(nm).getNotification("event:3",19));
        s.onMessageReceived(msg("client",B,"event","account","event:3",now+60));assertNotNull(shadowOf(nm).getNotification("event:3",19));
        ClientPushService.clear(app);s.onMessageReceived(msg("client",B,"event","account","event:4",now+60));
        assertEquals(0,shadowOf(nm).getAllNotifications().size());
        System.out.println("PASS stage9 native client: background callback, isolation, expiry, deep link, duplicate suppression, denied permission, rebinding and logout");
    }
}
