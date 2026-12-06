package io.github.brrt2143.marginocr;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.Intent;
import android.content.res.ColorStateList;
import android.database.Cursor;
import android.graphics.Typeface;
import android.graphics.drawable.ColorDrawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.graphics.drawable.StateListDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.MediaStore;
import android.provider.OpenableColumns;
import android.util.StateSet;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;
import android.window.OnBackInvokedCallback;
import android.window.OnBackInvokedDispatcher;

import androidx.core.content.FileProvider;

import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import org.json.JSONObject;

import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.io.OutputStreamWriter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.regex.Pattern;
import java.util.zip.ZipEntry;
import java.util.zip.ZipOutputStream;

public final class MainActivity extends Activity {
    private static final int CAPTURE = 1;
    private static final int PICK = 2;
    private static final int SAVE_ZIP = 3;
    private static final int SAVE_VAULT = 4;
    private static final int SAVE_MARKDOWN = 5;
    private static final int PAPER = 0xfff6f3ed;
    private static final int CARD = 0xfffffdf9;
    private static final int FOREST = 0xff244b3b;
    private static final int FOREST_SOFT = 0xffe5ede5;
    private static final int BORDER = 0xffd6dbd0;
    private static final int FOCUS_BORDER = 0xff8b462a;
    private static final long MAX_PHOTO_BYTES = 25L * 1024L * 1024L;
    private static final Pattern BOOK_MARKDOWN_PATH = Pattern.compile("/libros/([0-9a-f]{32})/notas\\.md");
    private static final ExecutorService worker = Executors.newSingleThreadExecutor();

    private record MarkdownRequest(String bookId, boolean includePage, boolean includeComments) {}

    private WebView web;
    private TextView status;
    private LinearLayout toolbar;
    private File capture;
    private Uri origin;
    private String code;
    private boolean preparingMarkdown;
    private MarkdownRequest pendingMarkdown;
    private OnBackInvokedCallback webBackCallback;
    private boolean checkingBack;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        if (state != null) {
            if (state.containsKey("capture")) {
                capture = new File(state.getString("capture"));
            }
            String bookId = state.getString("pendingMarkdownBook");
            if (bookId != null) {
                pendingMarkdown = new MarkdownRequest(bookId,
                        state.getBoolean("pendingMarkdownPage", true),
                        state.getBoolean("pendingMarkdownComments", true));
            }
        }
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(PAPER);
        root.setOnApplyWindowInsetsListener((view, insets) -> {
            int types = WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout();
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.VANILLA_ICE_CREAM) {
                types |= WindowInsets.Type.ime();
            }
            var areas = insets.getInsets(types);
            view.setPadding(areas.left, areas.top, areas.right, areas.bottom);
            return insets;
        });
        toolbar = new LinearLayout(this);
        toolbar.setBackgroundColor(CARD);
        toolbar.setPadding(dp(8), dp(7), dp(8), dp(7));
        toolbar.setVisibility(View.GONE);
        addButton("Capturar", "Capturar foto", true, this::capturePhoto);
        addButton("Importar", "Importar fotos", false, this::pickPhotos);
        addButton("Obsidian", "Exportar a Obsidian", false, this::chooseExport);
        root.addView(toolbar);
        status = new TextView(this);
        status.setText("Iniciando MarginOCR…");
        status.setTextColor(FOREST);
        status.setPadding(dp(16), dp(16), dp(16), dp(16));
        root.addView(status);
        web = new WebView(this);
        web.setVisibility(View.GONE);
        web.setBackgroundColor(PAPER);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setAllowFileAccess(false);
        web.getSettings().setAllowContentAccess(false);
        web.setWebViewClient(new LocalPages());
        web.setWebChromeClient(new WebChromeClient());
        root.addView(web, new LinearLayout.LayoutParams(-1, 0, 1));
        setContentView(root);
        styleSystemBars();

        worker.execute(() -> {
            try {
                if (!Python.isStarted()) {
                    Python.start(new AndroidPlatform(getApplicationContext()));
                }
                var python = Python.getInstance().getModule("marginocr_android");
                var engine = new AndroidOcr(getApplicationContext());
                var endpoint = new JSONObject(python.callAttr(
                        "start", getFilesDir().getAbsolutePath(), engine).toString());
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed()) {
                        return;
                    }
                    origin = Uri.parse(endpoint.optString("url"));
                    code = endpoint.optString("code");
                    toolbar.setVisibility(View.VISIBLE);
                    status.setVisibility(View.GONE);
                    web.setVisibility(View.VISIBLE);
                    web.loadUrl(origin.toString());
                });
            } catch (Exception | LinkageError error) {
                android.util.Log.e("MarginOCR", "Inicio de MarginOCR", error);
                runOnUiThread(() -> status.setText("No se pudo iniciar MarginOCR. Cierra la aplicación y vuelve a abrirla."));
            }
        });
    }

    @SuppressWarnings("deprecation")
    private void styleSystemBars() {
        var window = getWindow();
        window.setBackgroundDrawable(new ColorDrawable(PAPER));
        window.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.VANILLA_ICE_CREAM) {
            window.setStatusBarColor(PAPER);
            window.setNavigationBarColor(PAPER);
            window.setNavigationBarDividerColor(PAPER);
        }
        window.setStatusBarContrastEnforced(false);
        window.setNavigationBarContrastEnforced(false);
        var controller = window.getInsetsController();
        if (controller != null) {
            int appearance = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                    | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
            controller.setSystemBarsAppearance(appearance, appearance);
        }
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private GradientDrawable actionBackground(int color, int border, int strokeWidth) {
        var fill = new GradientDrawable();
        fill.setColor(color);
        fill.setCornerRadius(dp(8));
        fill.setStroke(dp(strokeWidth), border);
        return fill;
    }

    private void addButton(String text, String description, boolean primary, Runnable action) {
        Button button = new Button(this);
        button.setText(text);
        button.setContentDescription(description);
        button.setAllCaps(false);
        button.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        button.setTextSize(14);
        button.setLetterSpacing(0);
        button.setTextColor(primary ? CARD : FOREST);
        button.setMinWidth(0);
        button.setMinimumWidth(0);
        button.setMinHeight(dp(48));
        button.setMinimumHeight(dp(48));
        button.setPadding(dp(5), dp(8), dp(5), dp(8));
        button.setStateListAnimator(null);
        button.setBackgroundTintList(null);
        int fill = primary ? FOREST : FOREST_SOFT;
        var background = new StateListDrawable();
        background.addState(new int[]{android.R.attr.state_focused},
                actionBackground(fill, primary ? CARD : FOCUS_BORDER, 2));
        background.addState(StateSet.WILD_CARD, actionBackground(fill, primary ? FOREST : BORDER, 1));
        button.setBackground(new RippleDrawable(
                ColorStateList.valueOf(primary ? 0x3dfffdf9 : 0x29244b3b), background, null));
        button.setOnClickListener(view -> action.run());
        var size = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.MATCH_PARENT, 1);
        if (toolbar.getChildCount() != 0) {
            size.setMarginStart(dp(6));
        }
        toolbar.addView(button, size);
    }

    private boolean isLocal(Uri uri) {
        return origin != null && "http".equals(uri.getScheme())
                && "127.0.0.1".equals(uri.getHost()) && origin.getPort() == uri.getPort();
    }

    private boolean isInternalPage(String address) {
        if (address == null) {
            return false;
        }
        Uri uri = Uri.parse(address);
        String path = uri.getPath();
        return isLocal(uri) && !"/acceso".equals(path) && !"/salir".equals(path);
    }

    private int webBackSteps() {
        if (web == null || !web.canGoBack()) {
            return 0;
        }
        var history = web.copyBackForwardList();
        int current = history.getCurrentIndex();
        if (current <= 0) {
            return 0;
        }
        String address = history.getItemAtIndex(current).getUrl();
        if (!isInternalPage(address)) {
            return 0;
        }
        String path = Uri.parse(address).getPath();
        String reviewedPhoto = path != null && path.matches("/fotos/[0-9]+/revision")
                ? path.substring(0, path.lastIndexOf('/')) : null;
        for (int index = current - 1; index >= 0; index--) {
            String previous = history.getItemAtIndex(index).getUrl();
            if (!isInternalPage(previous)) {
                return 0;
            }
            String previousPath = Uri.parse(previous).getPath();
            boolean sameDraft = reviewedPhoto != null
                    && (reviewedPhoto.equals(previousPath) || path.equals(previousPath));
            if (!sameDraft && !address.equals(previous)) {
                return index - current;
            }
        }
        return 0;
    }

    @SuppressWarnings("deprecation")
    @Override
    public void onBackPressed() {
        int steps = webBackSteps();
        if (checkingBack) {
            return;
        }
        if (web == null || !isInternalPage(web.getUrl()) || backStaysOnPage(steps)) {
            finishBack(steps);
            return;
        }
        checkingBack = true;
        String address = web.getUrl();
        web.evaluateJavascript("""
                (() => {
                    const review = document.querySelector('[data-review]');
                    review?.dispatchEvent(new Event('marginocr:check-review'));
                    return review?.hasAttribute('data-review-changed') ?? false;
                })()
                """, dirty -> {
            if (isFinishing() || isDestroyed() || !address.equals(web.getUrl())) {
                checkingBack = false;
                return;
            }
            if ("true".equals(dirty)) {
                var dialog = new AlertDialog.Builder(this)
                        .setTitle("Cambios sin guardar")
                        .setMessage("Si vuelves, perderás los cambios de esta revisión.")
                        .setNegativeButton("Seguir editando", null)
                        .setPositiveButton("Salir sin guardar", (choice, which) -> web.evaluateJavascript(
                                "document.querySelector('[data-review]').dispatchEvent("
                                        + "new Event('marginocr:discard-review'))",
                                ignored -> {
                                    if (!isFinishing() && !isDestroyed() && address.equals(web.getUrl())) {
                                        finishBack(webBackSteps());
                                    }
                                }))
                        .create();
                dialog.setOnDismissListener(choice -> checkingBack = false);
                dialog.show();
            } else {
                checkingBack = false;
                finishBack(steps);
            }
        });
    }

    private boolean backStaysOnPage(int steps) {
        if (steps == 0) {
            return false;
        }
        var history = web.copyBackForwardList();
        var previous = history.getItemAtIndex(history.getCurrentIndex() + steps);
        if (previous == null) {
            return false;
        }
        var currentUri = Uri.parse(web.getUrl()).buildUpon().fragment(null).build();
        return currentUri.equals(Uri.parse(previous.getUrl()).buildUpon().fragment(null).build());
    }

    @SuppressWarnings("deprecation")
    private void finishBack(int steps) {
        if (steps != 0) {
            web.goBackOrForward(steps);
        } else {
            unregisterWebBack();
            super.onBackPressed();
        }
    }

    private void updateWebBack() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) {
            return;
        }
        if (webBackSteps() == 0) {
            unregisterWebBack();
        } else if (webBackCallback == null) {
            webBackCallback = this::onBackPressed;
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
                    OnBackInvokedDispatcher.PRIORITY_DEFAULT, webBackCallback);
        }
    }

    private void unregisterWebBack() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU && webBackCallback != null) {
            getOnBackInvokedDispatcher().unregisterOnBackInvokedCallback(webBackCallback);
            webBackCallback = null;
        }
    }

    @Override
    protected void onDestroy() {
        unregisterWebBack();
        super.onDestroy();
    }

    private final class LocalPages extends WebViewClient {
        @Override
        public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
            return isLocal(request.getUrl()) ? null : new WebResourceResponse(
                    "text/plain", "utf-8", 403, "Forbidden", java.util.Map.of(), null);
        }

        @Override
        public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
            Uri uri = request.getUrl();
            if (!isLocal(uri)) {
                return true;
            }
            String path = uri.getEncodedPath();
            if (request.isForMainFrame() && "GET".equals(request.getMethod()) && path != null) {
                var match = BOOK_MARKDOWN_PATH.matcher(path);
                if (match.matches()) {
                    saveBookMarkdown(new MarkdownRequest(match.group(1),
                            !"0".equals(uri.getQueryParameter("pagina")),
                            !"0".equals(uri.getQueryParameter("comentarios"))));
                    return true;
                }
            }
            return false;
        }

        @Override
        public void doUpdateVisitedHistory(WebView view, String url, boolean isReload) {
            updateWebBack();
        }

        @Override
        public void onPageFinished(WebView view, String url) {
            updateWebBack();
            Uri uri = Uri.parse(url);
            if (isLocal(uri) && "/acceso".equals(uri.getPath())) {
                view.evaluateJavascript(
                        """
                        (() => {
                            const form = document.querySelector('#token')?.form;
                            if (!form || form.dataset.autoLogin) return;
                            form.dataset.autoLogin = 'true';
                            const body = new URLSearchParams(new FormData(form));
                            body.set('token', %s);
                            fetch(form.action, {method: 'POST', body, credentials: 'same-origin'})
                                .then(response => {
                                    if (response.ok && response.redirected) location.replace(response.url);
                                    else throw new Error('login');
                                })
                                .catch(() => {
                                    const message = document.createElement('p');
                                    message.className = 'notice error';
                                    message.setAttribute('role', 'alert');
                                    message.textContent = 'No se pudo iniciar la sesión. Cierra MarginOCR y vuelve a abrirlo.';
                                    form.before(message);
                                });
                        })()
                        """.formatted(JSONObject.quote(code)), null);
            }
        }
    }

    private void pickPhotos() {
        Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        intent.addCategory(Intent.CATEGORY_OPENABLE);
        intent.setType("image/*");
        intent.putExtra(Intent.EXTRA_MIME_TYPES, new String[]{"image/jpeg", "image/png"});
        intent.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
        startActivityForResult(intent, PICK);
    }

    private void capturePhoto() {
        try {
            File captures = new File(getCacheDir(), "capturas");
            Files.createDirectories(captures.toPath());
            capture = File.createTempFile("foto-", ".jpg", captures);
            Uri uri = FileProvider.getUriForFile(this, getPackageName() + ".camera", capture);
            Intent intent = new Intent(MediaStore.ACTION_IMAGE_CAPTURE);
            intent.putExtra(MediaStore.EXTRA_OUTPUT, uri);
            intent.setClipData(ClipData.newRawUri("Foto", uri));
            intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
            startActivityForResult(intent, CAPTURE);
        } catch (Exception error) {
            clearCapture();
            message("No se pudo abrir la cámara.");
        }
    }

    private void chooseExport() {
        new AlertDialog.Builder(this)
                .setTitle("Exportar a Obsidian")
                .setItems(new String[]{"Elegir carpeta de la bóveda", "Guardar ZIP"}, (dialog, option) -> {
                    if (option == 0) {
                        startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE), SAVE_VAULT);
                    } else {
                        saveZip();
                    }
                }).show();
    }

    private void saveZip() {
        File vault = new File(getFilesDir(), "exportacion");
        String[] records = vault.list();
        if (records == null || records.length == 0) {
            message("Exporta un libro desde la bandeja para preparar el archivo.");
            return;
        }
        Intent intent = new Intent(Intent.ACTION_CREATE_DOCUMENT);
        intent.addCategory(Intent.CATEGORY_OPENABLE);
        intent.setType("application/zip");
        intent.putExtra(Intent.EXTRA_TITLE, "MarginOCR-Obsidian.zip");
        startActivityForResult(intent, SAVE_ZIP);
    }

    private void saveBookMarkdown(MarkdownRequest request) {
        if (preparingMarkdown || pendingMarkdown != null) {
            return;
        }
        preparingMarkdown = true;
        worker.execute(() -> {
            try {
                String filename = bookMarkdown(request, true);
                runOnUiThread(() -> selectMarkdownTarget(request, filename));
            } catch (Exception error) {
                runOnUiThread(() -> {
                    preparingMarkdown = false;
                    if (!isFinishing() && !isDestroyed()) {
                        message("No se pudieron preparar las notas. Comprueba que el libro tenga citas aprobadas.");
                    }
                });
            }
        });
    }

    private void selectMarkdownTarget(MarkdownRequest request, String filename) {
        preparingMarkdown = false;
        if (isFinishing() || isDestroyed()) {
            return;
        }
        Intent intent = new Intent(Intent.ACTION_CREATE_DOCUMENT);
        intent.addCategory(Intent.CATEGORY_OPENABLE);
        intent.setType("text/markdown");
        intent.putExtra(Intent.EXTRA_LOCAL_ONLY, true);
        intent.putExtra(Intent.EXTRA_TITLE, filename);
        pendingMarkdown = request;
        try {
            startActivityForResult(intent, SAVE_MARKDOWN);
        } catch (ActivityNotFoundException | SecurityException error) {
            pendingMarkdown = null;
            message("No se pudo abrir el selector de archivos.");
        }
    }

    @Override
    protected void onSaveInstanceState(Bundle state) {
        super.onSaveInstanceState(state);
        if (capture != null) {
            state.putString("capture", capture.getAbsolutePath());
        }
        if (pendingMarkdown != null) {
            state.putString("pendingMarkdownBook", pendingMarkdown.bookId());
            state.putBoolean("pendingMarkdownPage", pendingMarkdown.includePage());
            state.putBoolean("pendingMarkdownComments", pendingMarkdown.includeComments());
        }
    }

    @Override
    protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request == SAVE_MARKDOWN) {
            MarkdownRequest markdownRequest = pendingMarkdown;
            pendingMarkdown = null;
            if (result == RESULT_OK) {
                Uri destination = data != null ? data.getData() : null;
                if (markdownRequest == null || destination == null || !"content".equals(destination.getScheme())) {
                    message("El destino de las notas no está disponible.");
                } else {
                    worker.execute(() -> writeBookMarkdown(markdownRequest, destination));
                }
            }
            return;
        }
        if (result != RESULT_OK) {
            if (request == CAPTURE) {
                clearCapture();
            }
            return;
        }
        if (request == CAPTURE && capture != null) {
            File photo = capture;
            capture = null;
            worker.execute(() -> {
                try {
                    receive(photo, photo.getName());
                    message("Foto recibida. Abre la bandeja para revisar.");
                } catch (Exception error) {
                    message("La cámara no entregó una foto válida.");
                } finally {
                    photo.delete();
                }
            });
        } else if (request == PICK && data != null) {
            List<Uri> files = new ArrayList<>();
            ClipData batch = data.getClipData();
            if (batch != null) {
                for (int index = 0; index < batch.getItemCount(); index++) {
                    files.add(batch.getItemAt(index).getUri());
                }
            } else if (data.getData() != null) {
                files.add(data.getData());
            }
            worker.execute(() -> importPhotos(files));
        } else if (request == SAVE_ZIP && data != null && data.getData() != null) {
            worker.execute(() -> writeZip(data.getData()));
        } else if (request == SAVE_VAULT && data != null && data.getData() != null) {
            worker.execute(() -> writeVault(data.getData()));
        }
    }

    private void clearCapture() {
        if (capture != null) {
            capture.delete();
            capture = null;
        }
    }

    private void importPhotos(List<Uri> files) {
        int added = 0;
        for (Uri uri : files) {
            File staged = null;
            try {
                staged = File.createTempFile("importar-", ".part", getCacheDir());
                try (InputStream input = getContentResolver().openInputStream(uri);
                     OutputStream output = Files.newOutputStream(staged.toPath())) {
                    if (input == null) {
                        throw new IOException("Archivo no disponible.");
                    }
                    byte[] buffer = new byte[64 * 1024];
                    long size = 0;
                    for (int read; (read = input.read(buffer)) != -1; ) {
                        size += read;
                        if (size > MAX_PHOTO_BYTES) {
                            throw new IOException("La foto supera 25 MiB.");
                        }
                        output.write(buffer, 0, read);
                    }
                }
                receive(staged, fileName(uri));
                added++;
            } catch (Exception error) {
                android.util.Log.w("MarginOCR", "Se rechazó una importación.");
            } finally {
                if (staged != null) {
                    staged.delete();
                }
            }
        }
        message(added + " fotos recibidas de " + files.size() + ".");
    }

    private String fileName(Uri uri) {
        try (Cursor cursor = getContentResolver().query(
                uri, new String[]{OpenableColumns.DISPLAY_NAME}, null, null, null)) {
            if (cursor != null && cursor.moveToFirst() && cursor.getString(0) != null) {
                return new File(cursor.getString(0)).getName();
            }
        }
        return "foto.jpg";
    }

    private void receive(File photo, String name) {
        Python.getInstance().getModule("marginocr_android")
                .callAttr("receive", photo.getAbsolutePath(), name);
    }

    private String bookMarkdown(MarkdownRequest request, boolean filenameOnly) {
        var module = Python.getInstance().getModule("marginocr_android");
        if (request.includePage() && request.includeComments()) {
            return module.callAttr("book_markdown", request.bookId(), filenameOnly).toString();
        }
        return module.callAttr("book_markdown", request.bookId(), filenameOnly,
                request.includePage(), request.includeComments()).toString();
    }

    private void writeBookMarkdown(MarkdownRequest request, Uri document) {
        try {
            String markdown = bookMarkdown(request, false);
            OutputStream output = getContentResolver().openOutputStream(document, "wt");
            if (output == null) {
                throw new IOException("El destino no está disponible.");
            }
            try (var writer = new OutputStreamWriter(output, StandardCharsets.UTF_8)) {
                writer.write(markdown);
            }
            message("Notas guardadas en Markdown.");
        } catch (Exception error) {
            message("No se pudieron guardar las notas. Comprueba el destino y vuelve a intentarlo.");
        }
    }

    private void writeZip(Uri document) {
        var root = new File(getFilesDir(), "exportacion").toPath();
        try (OutputStream output = getContentResolver().openOutputStream(document, "w")) {
            if (output == null) {
                throw new IOException("El destino no está disponible.");
            }
            try (var files = Files.walk(root); var zip = new ZipOutputStream(output)) {
                for (var iterator = files.iterator(); iterator.hasNext(); ) {
                    var file = iterator.next();
                    String name = file.getFileName().toString();
                    if (!Files.isRegularFile(file) || Files.isSymbolicLink(file)
                            || !VaultFiles.isManagedFile(name)) {
                        continue;
                    }
                    zip.putNextEntry(new ZipEntry(root.relativize(file).toString()));
                    Files.copy(file, zip);
                    zip.closeEntry();
                }
            }
            message("ZIP de Obsidian guardado.");
        } catch (IOException error) {
            message("No se pudo guardar el ZIP. Comprueba el destino y vuelve a intentarlo.");
        }
    }

    private void writeVault(Uri folder) {
        var root = new File(getFilesDir(), "exportacion").toPath();
        try {
            int count = new VaultFiles(getContentResolver(), folder).export(root);
            message("Archivos de Obsidian escritos o actualizados: " + count + ".");
        } catch (Exception error) {
            message("No se completó la exportación. Comprueba los permisos de la bóveda y vuelve a intentarlo.");
        }
    }

    private void message(String text) {
        runOnUiThread(() -> Toast.makeText(this, text, Toast.LENGTH_LONG).show());
    }
}
