package app.danhub

import android.annotation.SuppressLint
import android.app.Activity
import android.content.Intent
import android.graphics.Bitmap
import android.net.Uri
import android.net.http.SslCertificate
import android.net.http.SslError
import android.os.Build
import android.os.Bundle
import android.view.KeyEvent
import android.view.View
import android.webkit.SslErrorHandler
import android.webkit.URLUtil
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import android.widget.ProgressBar
import android.widget.Toast
import okhttp3.Request
import java.io.File
import java.io.FileOutputStream
import kotlin.concurrent.thread

/** O painel completo do Dan Hub, dentro do app, aceitando apenas o certificado fixado. */
class PanelActivity : Activity() {
    private lateinit var web: WebView
    private lateinit var prefs: Prefs
    private var fileCallback: ValueCallback<Array<Uri>>? = null
    private lateinit var progress: ProgressBar

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        prefs = Prefs(this)
        val root = FrameLayout(this).apply { setBackgroundColor(Ui.BG) }
        web = WebView(this)
        progress = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
            isIndeterminate = true
        }
        root.addView(web, FrameLayout.LayoutParams(-1, -1))
        root.addView(progress, FrameLayout.LayoutParams(-1, Ui.dp(this, 4)))
        setContentView(root)
        window.statusBarColor = Ui.BG
        window.navigationBarColor = Ui.BG

        web.setBackgroundColor(Ui.BG)
        web.isFocusable = true
        web.isFocusableInTouchMode = true
        with(web.settings) {
            javaScriptEnabled = true
            domStorageEnabled = true
            databaseEnabled = true
            mediaPlaybackRequiresUserGesture = false
            mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
            allowFileAccess = false
            userAgentString = "$userAgentString DanHubApp/${BuildConfig.VERSION_NAME}"
            if (DeviceInfo(this@PanelActivity).isTv()) {
                useWideViewPort = true
                loadWithOverviewMode = true
            }
        }
        web.webViewClient = object : WebViewClient() {
            override fun onReceivedSslError(view: WebView, handler: SslErrorHandler, error: SslError) {
                val der = certBytes(error.certificate)
                if (der != null && Net.fingerprint(der) == prefs.fingerprint) {
                    handler.proceed() // é o Hub pareado (certificado autoassinado conferido pelo usuário)
                } else {
                    handler.cancel()
                    Toast.makeText(this@PanelActivity, "Certificado do Hub não confere. Conexão bloqueada.", Toast.LENGTH_LONG).show()
                }
            }

            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                val host = Uri.parse(prefs.hubUrl).host
                if (request.url.host == host) return false
                runCatching { startActivity(Intent(Intent.ACTION_VIEW, request.url)) }
                return true
            }

            override fun onPageStarted(view: WebView, url: String?, favicon: Bitmap?) {
                progress.visibility = View.VISIBLE
            }

            override fun onPageFinished(view: WebView, url: String?) {
                progress.visibility = View.GONE
            }
        }
        web.webChromeClient = object : WebChromeClient() {
            override fun onShowFileChooser(
                view: WebView, callback: ValueCallback<Array<Uri>>, params: FileChooserParams,
            ): Boolean {
                fileCallback?.onReceiveValue(null)
                fileCallback = callback
                val i = Intent(Intent.ACTION_GET_CONTENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*")
                    .putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true)
                return try {
                    startActivityForResult(Intent.createChooser(i, "Escolher arquivos"), 7)
                    true
                } catch (_: Exception) {
                    fileCallback = null
                    false
                }
            }
        }
        web.setDownloadListener { url, _, disposition, mime, _ -> download(url, disposition, mime) }
        if (savedInstanceState != null) web.restoreState(savedInstanceState) else web.loadUrl(prefs.hubUrl!!)
    }

    private fun certBytes(cert: SslCertificate?): ByteArray? {
        if (cert == null) return null
        if (Build.VERSION.SDK_INT >= 29) return cert.x509Certificate?.encoded
        return SslCertificate.saveState(cert).getByteArray("x509-certificate")
    }

    /** Downloads do Dan Share: baixados pelo app (certificado fixado) para Downloads/DanHub. */
    private fun download(url: String, disposition: String?, mime: String?) {
        val name = URLUtil.guessFileName(url, disposition, mime)
        Toast.makeText(this, "Baixando $name…", Toast.LENGTH_SHORT).show()
        thread {
            val r = runCatching {
                val tmp = File(cacheDir, "dl-" + System.currentTimeMillis())
                Net.pinned(prefs.fingerprint!!, 120).newCall(Request.Builder().url(url).build()).execute().use { resp ->
                    if (!resp.isSuccessful) throw IllegalStateException("Erro ${resp.code}")
                    resp.body!!.byteStream().use { inp -> FileOutputStream(tmp).use { inp.copyTo(it, 256 * 1024) } }
                }
                FileStore(this).publish(tmp, name)
            }
            runOnUiThread {
                r.onSuccess { uri ->
                    AgentService.showNotice(this, 50, "Download concluído", name,
                        Intent(this, PlayerActivity::class.java).setData(uri).putExtra("name", name))
                    Toast.makeText(this, "Salvo em ${FileStore(this).locationLabel()}", Toast.LENGTH_LONG).show()
                }
                r.onFailure { Toast.makeText(this, "Falha no download: ${it.message}", Toast.LENGTH_LONG).show() }
            }
        }
    }

    @Deprecated("API antiga, suficiente aqui")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != 7) return
        val cb = fileCallback ?: return
        fileCallback = null
        if (resultCode != RESULT_OK || data == null) {
            cb.onReceiveValue(null)
            return
        }
        val uris = ArrayList<Uri>()
        val clip = data.clipData
        if (clip != null) for (i in 0 until clip.itemCount) uris.add(clip.getItemAt(i).uri)
        else data.data?.let { uris.add(it) }
        cb.onReceiveValue(uris.toTypedArray())
    }

    override fun onKeyDown(keyCode: Int, event: KeyEvent?): Boolean {
        if (keyCode == KeyEvent.KEYCODE_BACK && web.canGoBack()) {
            web.goBack()
            return true
        }
        return super.onKeyDown(keyCode, event)
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        web.saveState(outState)
    }

    override fun onDestroy() {
        web.destroy()
        super.onDestroy()
    }
}
