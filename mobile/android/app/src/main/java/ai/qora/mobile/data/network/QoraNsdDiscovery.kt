package ai.qora.mobile.data.network

import android.content.Context
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import android.net.wifi.WifiManager
import android.os.Build
import androidx.annotation.RequiresApi
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import java.net.Inet4Address
import java.net.Inet6Address
import java.net.InetAddress
import java.util.ArrayDeque
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.Executors

data class DiscoveredServer(
    val serviceName: String,
    val host: String,
    val port: Int,
    val url: String,
)

class QoraNsdDiscovery(context: Context) {
    private val appContext = context.applicationContext
    private val nsdManager: NsdManager? =
        appContext.getSystemService(Context.NSD_SERVICE) as? NsdManager
    private val wifiManager: WifiManager? =
        appContext.applicationContext.getSystemService(Context.WIFI_SERVICE) as? WifiManager
    private var multicastLock: WifiManager.MulticastLock? = null

    private val _servers = MutableStateFlow<List<DiscoveredServer>>(emptyList())
    val servers: StateFlow<List<DiscoveredServer>> = _servers.asStateFlow()

    private val _isScanning = MutableStateFlow(false)
    val isScanning: StateFlow<Boolean> = _isScanning.asStateFlow()

    private val _errorMessage = MutableStateFlow<String?>(null)
    val errorMessage: StateFlow<String?> = _errorMessage.asStateFlow()

    private val resolveExecutor = Executors.newSingleThreadExecutor()
    private val lock = Any()
    private val pendingQueue = ArrayDeque<NsdServiceInfo>()
    private var isResolvingLegacy = false
    private var discoveryListener: NsdManager.DiscoveryListener? = null
    private val serviceInfoCallbacks = ConcurrentHashMap<String, Any>()

    fun startDiscovery() {
        val manager = nsdManager
        if (manager == null) {
            _errorMessage.value = "当前设备不支持局域网 NSD 服务发现"
            return
        }
        stopDiscovery()
        _errorMessage.value = null
        _servers.value = emptyList()
        acquireMulticastLock()

        val listener = object : NsdManager.DiscoveryListener {
            override fun onDiscoveryStarted(regType: String) {
                _isScanning.value = true
            }

            override fun onServiceFound(service: NsdServiceInfo) {
                if (!service.serviceType.contains(SERVICE_TYPE_PREFIX)) {
                    return
                }
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
                    registerInfoCallbackApi34(manager, service)
                } else {
                    enqueueLegacyResolve(manager, service)
                }
            }

            override fun onServiceLost(service: NsdServiceInfo) {
                val name = service.serviceName ?: return
                _servers.update { list -> list.filterNot { it.serviceName == name } }
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
                    unregisterInfoCallbackApi34(manager, name)
                }
            }

            override fun onDiscoveryStopped(serviceType: String) {
                _isScanning.value = false
            }

            override fun onStartDiscoveryFailed(serviceType: String, errorCode: Int) {
                _isScanning.value = false
                _errorMessage.value = "局域网扫描启动失败（错误码 $errorCode）"
                runCatching { manager.stopServiceDiscovery(this) }
                discoveryListener = null
                releaseMulticastLock()
            }

            override fun onStopDiscoveryFailed(serviceType: String, errorCode: Int) {
                _isScanning.value = false
                discoveryListener = null
                releaseMulticastLock()
            }
        }

        discoveryListener = listener
        try {
            manager.discoverServices(SERVICE_TYPE, NsdManager.PROTOCOL_DNS_SD, listener)
        } catch (err: Exception) {
            discoveryListener = null
            _isScanning.value = false
            releaseMulticastLock()
            _errorMessage.value = "局域网扫描启动异常：${err.message ?: "未知错误"}"
        }
    }

    fun stopDiscovery() {
        val manager = nsdManager
        if (manager != null) {
            discoveryListener?.let { listener ->
                runCatching { manager.stopServiceDiscovery(listener) }
            }
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
                serviceInfoCallbacks.keys.toList().forEach { name ->
                    unregisterInfoCallbackApi34(manager, name)
                }
            }
        }
        discoveryListener = null
        _isScanning.value = false

        synchronized(lock) {
            pendingQueue.clear()
            isResolvingLegacy = false
        }
        serviceInfoCallbacks.clear()
        releaseMulticastLock()
    }

    private fun acquireMulticastLock() {
        val wm = wifiManager ?: return
        runCatching {
            val existing = multicastLock ?: wm.createMulticastLock("qora_nsd_lock").also {
                it.setReferenceCounted(false)
                multicastLock = it
            }
            if (!existing.isHeld) {
                existing.acquire()
            }
        }
    }

    private fun releaseMulticastLock() {
        runCatching {
            multicastLock?.let { lock ->
                if (lock.isHeld) lock.release()
            }
        }
    }

    @RequiresApi(Build.VERSION_CODES.UPSIDE_DOWN_CAKE)
    private fun registerInfoCallbackApi34(manager: NsdManager, service: NsdServiceInfo) {
        val name = service.serviceName ?: return
        if (serviceInfoCallbacks.containsKey(name)) return

        val callback = object : NsdManager.ServiceInfoCallback {
            override fun onServiceInfoCallbackRegistrationFailed(errorCode: Int) {
                serviceInfoCallbacks.remove(name)
            }

            override fun onServiceUpdated(info: NsdServiceInfo) {
                val chosen = pickBestAddress(info.hostAddresses)
                addOrUpdateServer(info, chosen)
            }

            override fun onServiceLost() {
                _servers.update { list -> list.filterNot { it.serviceName == name } }
            }

            override fun onServiceInfoCallbackUnregistered() {
                serviceInfoCallbacks.remove(name)
            }
        }

        serviceInfoCallbacks[name] = callback
        runCatching {
            manager.registerServiceInfoCallback(service, resolveExecutor, callback)
        }.onFailure {
            serviceInfoCallbacks.remove(name)
        }
    }

    @RequiresApi(Build.VERSION_CODES.UPSIDE_DOWN_CAKE)
    private fun unregisterInfoCallbackApi34(manager: NsdManager, name: String) {
        val callback = serviceInfoCallbacks.remove(name) as? NsdManager.ServiceInfoCallback
            ?: return
        runCatching { manager.unregisterServiceInfoCallback(callback) }
    }

    @Suppress("DEPRECATION")
    private fun enqueueLegacyResolve(manager: NsdManager, service: NsdServiceInfo) {
        synchronized(lock) {
            pendingQueue.addLast(service)
            if (isResolvingLegacy) return
            isResolvingLegacy = true
        }
        resolveNextLegacy(manager)
    }

    @Suppress("DEPRECATION")
    private fun resolveNextLegacy(manager: NsdManager) {
        val next = synchronized(lock) {
            if (pendingQueue.isEmpty()) {
                isResolvingLegacy = false
                return
            }
            pendingQueue.removeFirst()
        }

        val listener = object : NsdManager.ResolveListener {
            override fun onResolveFailed(serviceInfo: NsdServiceInfo, errorCode: Int) {
                resolveNextLegacy(manager)
            }

            override fun onServiceResolved(serviceInfo: NsdServiceInfo) {
                addOrUpdateServer(serviceInfo, serviceInfo.host)
                resolveNextLegacy(manager)
            }
        }

        try {
            manager.resolveService(next, listener)
        } catch (_: Exception) {
            resolveNextLegacy(manager)
        }
    }

    private fun pickBestAddress(addresses: List<InetAddress>): InetAddress? {
        // Prefer IPv4, then non-link-local IPv6, avoiding fe80:: which fails without scope ID.
        return addresses.firstOrNull { it is Inet4Address }
            ?: addresses.firstOrNull { !it.isLinkLocalAddress }
            ?: addresses.firstOrNull()
    }

    private fun addOrUpdateServer(info: NsdServiceInfo, address: InetAddress?) {
        val name = info.serviceName ?: return
        val port = info.port
        if (port <= 0) return

        val attributes = info.attributes
        val hostTxt = attributes["host"]?.decodeToString()?.trim()?.trimEnd('.').orEmpty()
        val formattedHost = if (hostTxt.isNotEmpty()) {
            // Prefer advertised .local hostname (permitted by network_security_config and DHCP-safe).
            hostTxt
        } else {
            val addr = address ?: return
            val rawHost = addr.hostAddress?.substringBefore('%').orEmpty()
            if (rawHost.isBlank()) return
            if (addr is Inet6Address) "[$rawHost]" else rawHost
        }

        val schemeAttr = attributes["scheme"]?.decodeToString()?.lowercase()
        val tlsAttr = attributes["tls"]?.decodeToString()?.lowercase()
        val scheme = when {
            schemeAttr == "https" || tlsAttr == "1" || tlsAttr == "true" -> "https"
            else -> "http"
        }

        // Ignore legacy `path=/api/health` TXT record — Qora API client appends `/api/*` paths itself.
        val pathAttr = attributes["path"]?.decodeToString()?.trim()?.trimEnd('/').orEmpty()
        val basePath = if (pathAttr.isEmpty() || pathAttr == "/api/health" || pathAttr == "/api") {
            ""
        } else if (!pathAttr.startsWith("/")) {
            "/$pathAttr"
        } else {
            pathAttr
        }

        val url = "$scheme://$formattedHost:$port$basePath"
        val discovered = DiscoveredServer(
            serviceName = name,
            host = formattedHost,
            port = port,
            url = url,
        )

        _servers.update { existing ->
            val updated = existing.filterNot { it.serviceName == name } + discovered
            updated.sortedBy { it.serviceName.lowercase() }
        }
    }

    fun release() {
        stopDiscovery()
        resolveExecutor.shutdownNow()
    }

    companion object {
        const val SERVICE_TYPE = "_qora._tcp."
        private const val SERVICE_TYPE_PREFIX = "_qora._tcp"
    }
}
