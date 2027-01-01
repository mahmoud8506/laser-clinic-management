package com.candles.clinic

import android.annotation.SuppressLint
import android.app.AlertDialog
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.net.Uri
import android.os.Bundle
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.webkit.CookieManager
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.EditText
import android.widget.FrameLayout

import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.appcompat.app.AppCompatActivity

/**
 * تطبيق عيادات كاندلز — غلاف بسيط بيفتح موقع البرنامج (نسخة بايثون) في شاشة كاملة.
 *
 * - بيفتح آخر صفحة كان عليها (أو الصفحة الرئيسية أول مرة).
 * - زرار الرجوع بيرجع في صفحات الموقع، ولو مفيش صفحة قبل كده بيقفل التطبيق.
 * - رفع الصور من الموقع شغّال (اختيار صورة/كاميرا).
 * - طريقة مخفية لتغيير العنوان: ضغطة طويلة على وسط الشريط العلوي (منطقة 56dp) — بعيد عن زر القائمة ☰.
 */
class MainActivity : AppCompatActivity() {

    private lateinit var web: WebView
    private var filePathCallback: ValueCallback<Array<Uri>>? = null
    private var lastUrl: String = ""
    private var logoutPending = false

    private val prefs by lazy { getSharedPreferences("candles", Context.MODE_PRIVATE) }

    private fun homeUrl(): String = prefs.getString("home", DEFAULT_HOME) ?: DEFAULT_HOME

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        val root = FrameLayout(this)
        root.setBackgroundColor(Color.parseColor("#FAF6F2"))

        web = WebView(this)
        root.addView(
            web,
            FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT
            )
        )

        // منطقة مخفية (56dp) في وسط الشريط العلوي: ضغطة طويلة = تغيير عنوان الموقع.
        // مهم: كانت في الركن الأعلى (START) وده كان فوق زر ☰ بالظبط فكان بيمنع أي ضغطة عليه.
        val hotspot = View(this)
        val hs = (56 * resources.displayMetrics).toInt()
        val hp = FrameLayout.LayoutParams(hs, hs)
        hp.gravity = Gravity.TOP or Gravity.CENTER_HORIZONTAL
        root.addView(hotspot, hp)
        hotspot.setOnLongClickListener {
            showAddressDialog()
            true
        }

        setContentView(root)

        with(web.settings) {
            javaScriptEnabled = true
            domStorageEnabled = true
            databaseEnabled = true
            loadWithOverviewMode = true
            useWideViewPort = true
            builtInZoomControls = false
            displayZoomControls = false
            mediaPlaybackRequiresUserGesture = false
            cacheMode = WebSettings.LOAD_DEFAULT
            mixedContentMode = WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE
            userAgentString = userAgentString + " CandlesClinicApp/1.0"
        }
        // تصحيح أخطاء الصفحة من داخل التطبيق (chrome://inspect) + بانر يوضّح أي خطأ JS
        WebView.setWebContentsDebuggingEnabled(true)
        CookieManager.getInstance().setAcceptCookie(true)
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, true)

        web.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(
                view: WebView,
                request: WebResourceRequest
            ): Boolean {
                val url = request.url.toString()
                if (isLogoutUrl(url)) logoutPending = true
                // التليفون والواتساب والميل تفتح بره التطبيق
                if (url.startsWith("tel:") || url.startsWith("whatsapp:") ||
                    url.startsWith("mailto:") || url.startsWith("sms:")
                ) {
                    return try {
                        startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
                        true
                    } catch (e: Exception) {
                        true
                    }
                }
                return false
            }

            override fun onPageFinished(view: WebView, url: String) {
                super.onPageFinished(view, url)
                // لو السكربتات بتقع جوه الـWebView، البانر ده هيورينا الخطأ بالظبط
                view.evaluateJavascript(
                    "(function(){" +
                    "if(window.__candlesDiag){return;}window.__candlesDiag=true;" +
                    "window.addEventListener('error',function(e){" +
                    "var d=document.createElement('div');" +
                    "d.style.cssText='position:fixed;left:0;right:0;bottom:0;z-index:99999;background:#B00020;color:#fff;font:12px Tahoma;padding:8px;direction:ltr;white-space:pre-wrap';" +
                    "d.textContent='JS ERROR: '+(e.message||'')+' @ '+(e.filename||'')+':'+(e.lineno||'');" +
                    "document.body.appendChild(d);});" +
                    "document.addEventListener('DOMContentLoaded',function(){" +
                    "var b=document.getElementById('navToggle');" +
                    "if(b){b.style.outline='3px solid #25D366';}});" +
                    "})();", null)
                if (logoutPending && !isLogoutUrl(url)) {
                    // اتسجّل خروج: نروح لصفحة البداية، ومن غير تاريخ يرجع للاكونت
                    logoutPending = false
                    web.clearHistory()
                    web.loadUrl(landingUrl())
                    return
                }
                if (url.startsWith("http")) {
                    lastUrl = url
                    prefs.edit().putString("last", url).apply()
                }
            }
        }

        web.webChromeClient = object : WebChromeClient() {
            override fun onShowFileChooser(
                view: WebView,
                callback: ValueCallback<Array<Uri>>,
                params: WebChromeClient.FileChooserParams
            ): Boolean {
                filePathCallback?.onReceiveValue(null)
                filePathCallback = callback
                return try {
                    startActivityForResult(params.createIntent(), REQ_FILE)
                    true
                } catch (e: Exception) {
                    filePathCallback = null
                    false
                }
            }
        }

        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                // 1) جوّه الحساب: الرجوع في الصفحات اللي اتفتحت زي أي تطبيق.
                if (web.canGoBack()) {
                    web.goBack()
                    return
                }
                // 2) أول صفحة جوّه الحساب (لوحة التحكم مثلًا): ارجع لصفحة البداية
                //    بدل ما التطبيق يقفل في وش المستخدم.
                val cur = web.url ?: ""
                if (!samePage(cur, landingUrl())) {
                    web.loadUrl(landingUrl())
                    return
                }
                // 3) إحنا على صفحة البداية: ضغطة تانية تقفل التطبيق.
                finish()
            }
        })

        if (savedInstanceState != null) {
            web.restoreState(savedInstanceState)
        } else {
            web.loadUrl(homeUrl())
        }
    }

    private fun showAddressDialog() {
        val input = EditText(this)
        input.setText(homeUrl())
        input.setSingleLine(true)
        AlertDialog.Builder(this)
            .setTitle("عنوان الموقع")
            .setMessage("اكتب عنوان الموقع اللي التطبيق يفتحه")
            .setView(input)
            .setPositiveButton("حفظ") { _, _ ->
                var url = input.text.toString().trim()
                if (url.isEmpty()) return@setPositiveButton
                if (!url.startsWith("http")) url = "https://$url"
                prefs.edit().putString("home", url).remove("last").apply()
                web.loadUrl(url)
                Toast.makeText(this, "تم الحفظ", Toast.LENGTH_SHORT).show()
            }
            .setNeutralButton("الافتراضي") { _, _ ->
                prefs.edit().remove("home").remove("last").apply()
                web.loadUrl(DEFAULT_HOME)
            }
            .setNegativeButton("إلغاء", null)
            .show()
    }

    private fun isLogoutUrl(u: String): Boolean {
        val path = u.substringAfter("://", u).substringAfter('/', "").substringBefore('?')
        return path.trimEnd('/').lowercase().endsWith("/logout")
    }

    private fun landingUrl(): String {
        val home = homeUrl()
        val scheme = if (home.startsWith("http://")) "http://" else "https://"
        val host = home.removePrefix("https://").removePrefix("http://").substringBefore('/')
        return scheme + host + "/landing"
    }

    private fun samePage(a: String, b: String): Boolean {
        fun norm(u: String): String {
            var s = u.trim().trimEnd('/')
            s = s.removePrefix("https://").removePrefix("http://")
            return s.lowercase()
        }
        return norm(a) == norm(b)
    }

    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        if (requestCode == REQ_FILE) {
            var result: Array<Uri>? = null
            if (resultCode == RESULT_OK && data != null) {
                val clip = data.clipData
                result = if (clip != null) {
                    Array(clip.itemCount) { clip.getItemAt(it).uri }
                } else {
                    data.data?.let { arrayOf(it) }
                }
            }
            filePathCallback?.onReceiveValue(result)
            filePathCallback = null
        }
        super.onActivityResult(requestCode, resultCode, data)
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        web.saveState(outState)
    }

    companion object {
        private const val DEFAULT_HOME = "https://candlesclinic.pythonanywhere.com/landing"
        private const val REQ_FILE = 1001
    }
}
