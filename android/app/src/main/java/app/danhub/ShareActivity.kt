package app.danhub

import android.app.Activity
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.widget.Toast

/** "Compartilhar → Enviar ao Dan Hub": entrega os arquivos ao agente, que envia ao Hub (pasta Recebidos). */
class ShareActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val prefs = Prefs(this)
        if (!prefs.paired || !prefs.agentEnabled) {
            Toast.makeText(this, "Conecte este aparelho ao Dan Hub primeiro (abra o app Dan Hub).", Toast.LENGTH_LONG).show()
            startActivity(Intent(this, MainActivity::class.java))
            finish()
            return
        }
        val uris = ArrayList<Uri>()
        @Suppress("DEPRECATION")
        when (intent.action) {
            Intent.ACTION_SEND -> intent.getParcelableExtra<Uri>(Intent.EXTRA_STREAM)?.let { uris.add(it) }
            Intent.ACTION_SEND_MULTIPLE -> intent.getParcelableArrayListExtra<Uri>(Intent.EXTRA_STREAM)?.let { uris.addAll(it) }
        }
        if (uris.isEmpty()) {
            Toast.makeText(this, "Nada para enviar.", Toast.LENGTH_SHORT).show()
            finish()
            return
        }
        // concede leitura ao serviço (mesmo app) e entrega a lista
        val svc = Intent(this, AgentService::class.java).setAction(AgentService.ACTION_UPLOAD)
            .putParcelableArrayListExtra("uris", uris).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        // a permissão de leitura só acompanha URIs que estão no ClipData da intent
        val clip = android.content.ClipData.newRawUri("arquivos", uris[0])
        for (i in 1 until uris.size) clip.addItem(android.content.ClipData.Item(uris[i]))
        svc.clipData = clip
        if (android.os.Build.VERSION.SDK_INT >= 26) startForegroundService(svc) else startService(svc)
        Toast.makeText(this, "Enviando ${uris.size} arquivo(s) ao Dan Hub…", Toast.LENGTH_LONG).show()
        finish()
    }
}
