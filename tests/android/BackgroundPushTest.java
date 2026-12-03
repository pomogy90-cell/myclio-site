package ru.klio.push;

import android.Manifest;
import android.app.Application;
import android.app.Notification;
import android.app.NotificationManager;
import android.content.Context;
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
public class BackgroundPushTest {
    private static final String TOKEN="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
    private static final String CALL="12345678-1234-1234-1234-123456789abc";
    private RemoteMessage message(String kind,String role,String binding,long expires,String event) {
        return new RemoteMessage.Builder("test")
            .addData("kind",kind).addData("role",role).addData("binding",binding)
            .addData("expires",Long.toString(expires)).addData("event_id",event)
            .addData("call_id",CALL).addData("open","comms")
            .addData("title","КЛИО").addData("body","Откройте приложение").build();
    }
    @Test public void serviceReceivesWithoutActivityAndRejectsWrongRecipient() {
        Application app=RuntimeEnvironment.getApplication();
        shadowOf(app).grantPermissions(Manifest.permission.POST_NOTIFICATIONS);
        app.getSharedPreferences("klio_scoped_push",Context.MODE_PRIVATE).edit().putString("session",TOKEN).commit();
        KlioPushService service=Robolectric.buildService(KlioPushService.class).create().get();
        NotificationManager nm=service.getSystemService(NotificationManager.class);
        String role=PushClient.role(app), hash=PushClient.digest(TOKEN);
        String wrong="employee".equals(role)?"owner":"employee";
        long now=System.currentTimeMillis()/1000L;
        service.onMessageReceived(message("message",wrong,hash,now+60,"wrong-role"));
        service.onMessageReceived(message("message",role,"bad",now+60,"wrong-binding"));
        service.onMessageReceived(message("message",role,hash,now-1,"expired"));
        assertEquals(0,shadowOf(nm).getAllNotifications().size());
        service.onMessageReceived(message("message",role,hash,now+60,"message"));
        Notification msg=shadowOf(nm).getNotification("message",18);
        assertNotNull(msg);
        assertEquals("klio_messages_v18",msg.getChannelId());
        assertEquals("comms",shadowOf(msg.contentIntent).getSavedIntent().getStringExtra("open"));
        nm.cancel("message",18);
        service.onMessageReceived(message("message",role,hash,now+60,"message"));
        assertNull(shadowOf(nm).getNotification("message",18));
        shadowOf(app).denyPermissions(Manifest.permission.POST_NOTIFICATIONS);
        service.onMessageReceived(message("message",role,hash,now+60,"denied"));
        assertNull(shadowOf(nm).getNotification("denied",18));
        shadowOf(app).grantPermissions(Manifest.permission.POST_NOTIFICATIONS);
        service.onMessageReceived(message("call",role,hash,now+55,"call"));
        Notification ring=shadowOf(nm).getNotification("call:"+CALL,18);
        assertNotNull(ring);
        assertEquals("klio_calls_v18",ring.getChannelId());
        assertEquals(Notification.CATEGORY_CALL,ring.category);
        assertTrue(ring.getTimeoutAfter()>0);
        assertEquals("comms",shadowOf(ring.contentIntent).getSavedIntent().getStringExtra("open"));
        service.onMessageReceived(message("call_end",role,hash,now+60,"end"));
        assertNull(shadowOf(nm).getNotification("call:"+CALL,18));
        service.onMessageReceived(message("call",role,hash,now+55,"late"));
        assertNull(shadowOf(nm).getNotification("call:"+CALL,18));
        String next="bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";
        PushClient.bind(app,next);
        service.onMessageReceived(message("message",role,hash,now+60,"old-device-binding"));
        assertEquals(0,shadowOf(nm).getAllNotifications().size());
        service.onMessageReceived(message("message",role,PushClient.digest(next),now+60,"new-device-binding"));
        assertNotNull(shadowOf(nm).getNotification("new-device-binding",18));
        PushClient.clear(app);
        assertEquals(0,shadowOf(nm).getAllNotifications().size());
        service.onMessageReceived(message("message",role,hash,now+60,"after-logout"));
        assertEquals(0,shadowOf(nm).getAllNotifications().size());
        System.out.println("PASS native background service "+role+": message, incoming call, deep link, end, late call, wrong role, expired binding, duplicate after dismissal, permission denied, rotation and logout");
    }
}
