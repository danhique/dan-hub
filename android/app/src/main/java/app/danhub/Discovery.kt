package app.danhub

import android.content.Context
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import android.net.wifi.WifiManager
import android.os.Handler
import android.os.Looper
import java.net.Inet4Address
import java.util.concurrent.ConcurrentLinkedQueue

/** Encontra o Dan Hub na rede via mDNS (o servidor anuncia "_danhub._tcp"). */
class Discovery(context: Context, private val onFound: (String) -> Unit) {
    private val nsd = context.getSystemService(Context.NSD_SERVICE) as NsdManager
    private val wifi = context.applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
    private var lock: WifiManager.MulticastLock? = null
    private val queue = ConcurrentLinkedQueue<NsdServiceInfo>()
    private val found = HashSet<String>()
    private val main = Handler(Looper.getMainLooper())
    @Volatile private var resolving = false
    private var listener: NsdManager.DiscoveryListener? = null

    fun start() {
        lock = wifi.createMulticastLock("danhub-mdns").apply { setReferenceCounted(false); acquire() }
        val l = object : NsdManager.DiscoveryListener {
            override fun onDiscoveryStarted(serviceType: String) {}
            override fun onDiscoveryStopped(serviceType: String) {}
            override fun onStartDiscoveryFailed(serviceType: String, errorCode: Int) {}
            override fun onStopDiscoveryFailed(serviceType: String, errorCode: Int) {}
            override fun onServiceLost(info: NsdServiceInfo) {}
            override fun onServiceFound(info: NsdServiceInfo) {
                queue.add(info)
                resolveNext()
            }
        }
        listener = l
        try {
            nsd.discoverServices("_danhub._tcp.", NsdManager.PROTOCOL_DNS_SD, l)
        } catch (_: Exception) {
        }
    }

    @Suppress("DEPRECATION")
    private fun resolveNext() {
        if (resolving) return
        val info = queue.poll() ?: return
        resolving = true
        try {
            nsd.resolveService(info, object : NsdManager.ResolveListener {
                override fun onResolveFailed(serviceInfo: NsdServiceInfo, errorCode: Int) {
                    resolving = false
                    resolveNext()
                }

                override fun onServiceResolved(serviceInfo: NsdServiceInfo) {
                    resolving = false
                    val host = serviceInfo.host
                    if (host is Inet4Address) {
                        val url = "https://${host.hostAddress}:${serviceInfo.port}"
                        if (found.add(url)) main.post { onFound(url) }
                    }
                    resolveNext()
                }
            })
        } catch (_: Exception) {
            resolving = false
        }
    }

    fun stop() {
        try {
            listener?.let { nsd.stopServiceDiscovery(it) }
        } catch (_: Exception) {
        }
        listener = null
        try {
            lock?.release()
        } catch (_: Exception) {
        }
    }
}
