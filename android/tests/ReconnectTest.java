package local.codex.deck;

import java.net.ConnectException;
import java.net.NoRouteToHostException;
import java.net.SocketTimeoutException;
import javax.net.ssl.SSLHandshakeException;

public class ReconnectTest {
    private static void failRound(Reconnect r, int expected) throws Exception {
        assert r.canPoll("a") && r.canPoll("b");
        assert !r.failed("a", 2, true);
        assert !r.canPoll("a") && r.canPoll("b");
        assert !r.failed("a", 2, true);
        assert r.failed("b", 2, true);
        assert r.snapshot().getInt("rounds") == expected;
    }
    public static void main(String[] args) throws Exception {
        Reconnect r = new Reconnect("");
        long now = 20 * 60 * 1000;
        for (int i = 1; i < 6; i++) {
            failRound(r, i);
            assert !r.allowWifi(now, 0);
        }
        failRound(r, 6);
        assert !r.allowWifi(now, now - Reconnect.WIFI_COOLDOWN + 1);
        assert r.allowWifi(now, 0);
        for (int i = 7; i <= 30; i++) {
            failRound(r, i);
            assert !r.allowWifi(now, 0);
            assert r.stopped() == (i == 30);
        }
        assert !r.canPoll("a") && !r.canPoll("b");
        assert !r.failed("a", 1, true);
        r = new Reconnect(r.snapshot().toString());
        assert r.stopped() && !r.snapshot().getBoolean("paused");
        for (int cycle = 0; cycle < 2; cycle++) {
            assert r.choose(true) && !r.choose(true);
            for (int i = 1; i <= 100; i++) {
                failRound(r, i);
                assert r.stopped() == (i == 100);
                assert !r.allowWifi(now + Reconnect.WIFI_COOLDOWN, now);
            }
        }
        assert r.choose(false) && !r.choose(false);
        r = new Reconnect(r.snapshot().toString());
        assert r.snapshot().getBoolean("paused") && !r.canPoll("a");
        assert r.choose(true);
        failRound(r, 1);
        assert r.connected();
        assert r.snapshot().getInt("rounds") == 0 && r.snapshot().getInt("limit") == 30;
        for (int i = 0; i < 150; i++) {
            assert !r.failed("offline", 2, true);
            r.connected();
            assert !r.stopped() && !r.allowWifi(now, 0);
        }
        for (int i = 0; i < 8; i++) {
            assert r.failed("only", 1, false);
            assert !r.allowWifi(now, 0);
        }
        ConnectionLog.Poll p = new ConnectionLog.Poll(0);
        assert Reconnect.unreachable(p, new NoRouteToHostException());
        assert Reconnect.unreachable(p, new SocketTimeoutException());
        assert !Reconnect.unreachable(p, new ConnectException("Connection refused"));
        assert !Reconnect.unreachable(p, new SSLHandshakeException("certificate"));
        p.step = "read";
        assert !Reconnect.unreachable(p, new SocketTimeoutException());
        p.http = 401;
        assert !Reconnect.unreachable(p, null);
        System.out.println("PASS 30/100/100, restart, pause, partial outages, single repair, cooldown and failure types");
    }
}
