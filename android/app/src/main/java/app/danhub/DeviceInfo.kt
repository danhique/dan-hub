package app.danhub

import android.app.ActivityManager
import android.app.UiModeManager
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.net.TrafficStats
import android.net.wifi.WifiManager
import android.os.BatteryManager
import android.os.Build
import android.os.Environment
import android.os.StatFs
import android.os.SystemClock
import android.provider.Settings
import org.json.JSONArray
import org.json.JSONObject
import java.net.Inet4Address
import java.net.NetworkInterface

/** Informações e métricas do aparelho, no formato que o servidor Dan Hub espera. */
class DeviceInfo(private val ctx: Context) {
    private var lastRx = -1L
    private var lastTx = -1L
    private var lastT = 0L

    fun kind(): String {
        val ui = ctx.getSystemService(Context.UI_MODE_SERVICE) as UiModeManager
        val pm = ctx.packageManager
        if (ui.currentModeType == Configuration.UI_MODE_TYPE_TELEVISION ||
            pm.hasSystemFeature(PackageManager.FEATURE_LEANBACK) ||
            !pm.hasSystemFeature(PackageManager.FEATURE_TOUCHSCREEN)
        ) {
            return "tvbox"
        }
        return if (ctx.resources.configuration.smallestScreenWidthDp >= 600) "tablet" else "phone"
    }

    fun isTv(): Boolean = kind() == "tvbox"

    fun name(): String {
        val custom = try {
            Settings.Global.getString(ctx.contentResolver, "device_name")
        } catch (_: Exception) {
            null
        }
        return if (!custom.isNullOrBlank()) custom else "${Build.MANUFACTURER} ${Build.MODEL}".trim()
    }

    private fun hasBattery(): Boolean {
        val i = ctx.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED)) ?: return false
        return i.getBooleanExtra(BatteryManager.EXTRA_PRESENT, false) && kind() != "tvbox"
    }

    fun platform(): JSONObject {
        val am = ctx.getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager
        val mi = ActivityManager.MemoryInfo().also { am.getMemoryInfo(it) }
        return JSONObject()
            .put("system", "Android")
            .put("release", Build.VERSION.RELEASE)
            .put("version", "SDK ${Build.VERSION.SDK_INT}")
            .put("machine", Build.SUPPORTED_ABIS.firstOrNull() ?: "")
            .put("model", "${Build.MANUFACTURER} ${Build.MODEL}")
            .put("kind", kind())
            .put("cpu_count", Runtime.getRuntime().availableProcessors())
            .put("mem_total", mi.totalMem)
            .put("battery", hasBattery())
    }

    fun ips(): JSONArray {
        val out = JSONArray()
        try {
            for (ni in NetworkInterface.getNetworkInterfaces()) {
                for (a in ni.inetAddresses) {
                    if (a is Inet4Address && !a.isLoopbackAddress) out.put(a.hostAddress)
                }
            }
        } catch (_: Exception) {
        }
        return out
    }

    @Suppress("DEPRECATION")
    fun metrics(): JSONObject {
        val am = ctx.getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager
        val mi = ActivityManager.MemoryInfo().also { am.getMemoryInfo(it) }
        val used = mi.totalMem - mi.availMem
        val now = SystemClock.elapsedRealtime()
        val rx = TrafficStats.getTotalRxBytes()
        val tx = TrafficStats.getTotalTxBytes()
        var rxRate = 0.0
        var txRate = 0.0
        if (lastRx >= 0 && now > lastT) {
            val dt = (now - lastT) / 1000.0
            rxRate = (rx - lastRx) / dt
            txRate = (tx - lastTx) / dt
        }
        lastRx = rx; lastTx = tx; lastT = now

        val disks = JSONArray()
        try {
            val dir = Environment.getDataDirectory()
            val st = StatFs(dir.path)
            val total = st.blockCountLong * st.blockSizeLong
            val free = st.availableBlocksLong * st.blockSizeLong
            disks.put(JSONObject().put("mount", "Armazenamento interno").put("total", total)
                .put("used", total - free).put("percent", if (total > 0) (total - free) * 100.0 / total else 0.0))
        } catch (_: Exception) {
        }

        val m = JSONObject()
            .put("cpu", JSONObject.NULL) // Android 8+ não permite que apps leiam o uso total de CPU
            .put("cpu_count", Runtime.getRuntime().availableProcessors())
            .put("mem_total", mi.totalMem).put("mem_used", used)
            .put("mem_percent", if (mi.totalMem > 0) used * 100.0 / mi.totalMem else 0.0)
            .put("disks", disks)
            .put("net_rx_rate", rxRate).put("net_tx_rate", txRate)
            .put("boot_time", System.currentTimeMillis() / 1000.0 - now / 1000.0)
            .put("ips", ips())

        val bi = ctx.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        if (bi != null && hasBattery()) {
            val level = bi.getIntExtra(BatteryManager.EXTRA_LEVEL, -1)
            val scale = bi.getIntExtra(BatteryManager.EXTRA_SCALE, 100)
            val plugged = bi.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) != 0
            if (level >= 0) m.put("battery", JSONObject().put("percent", level * 100 / scale).put("plugged", plugged))
        }
        try {
            val wm = ctx.applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
            val info = wm.connectionInfo
            if (info != null && info.networkId != -1) {
                val pct = WifiManager.calculateSignalLevel(info.rssi, 101)
                m.put("wifi", JSONObject().put("percent", pct).put("dbm", info.rssi)
                    .put("rate_mbps", info.linkSpeed.toString()))
            }
        } catch (_: Exception) {
        }
        return m
    }
}
