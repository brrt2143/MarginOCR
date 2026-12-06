package io.github.brrt2143.marginocr;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;

import com.googlecode.tesseract.android.ResultIterator;
import com.googlecode.tesseract.android.TessBaseAPI;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.StandardCopyOption;
import java.util.Arrays;
import java.util.HashMap;

public final class AndroidOcr {
    private final File modelRoot;

    public AndroidOcr(Context context) throws IOException {
        modelRoot = new File(context.getFilesDir(), "tesseract");
        File directory = new File(modelRoot, "tessdata");
        Files.createDirectories(directory.toPath());
        for (String language : new String[]{"spa", "eng"}) {
            String basename = language + ".traineddata";
            File destination = new File(directory, basename);
            if (!destination.isFile()) {
                File temp = File.createTempFile(language, ".part", directory);
                try (InputStream input = context.getAssets().open("tessdata/" + basename)) {
                    Files.copy(input, temp.toPath(), StandardCopyOption.REPLACE_EXISTING);
                    Files.move(temp.toPath(), destination.toPath(), StandardCopyOption.ATOMIC_MOVE);
                } finally {
                    Files.deleteIfExists(temp.toPath());
                }
            }
        }
    }

    public String readWords(byte[] png, String language) throws JSONException {
        Bitmap image = BitmapFactory.decodeByteArray(png, 0, png.length);
        if (image == null) {
            throw new IllegalArgumentException("Tesseract no pudo leer la imagen.");
        }
        TessBaseAPI api = new TessBaseAPI();
        try {
            if (!api.init(modelRoot.getAbsolutePath(), language)) {
                throw new IllegalStateException("Tesseract no pudo cargar los idiomas solicitados.");
            }
            api.setPageSegMode(TessBaseAPI.PageSegMode.PSM_AUTO);
            api.setImage(image);
            api.getUTF8Text();

            JSONObject words = new JSONObject();
            String[] columns = {"text", "conf", "left", "top", "width", "height", "ocr_line"};
            for (String key : columns) {
                words.put(key, new JSONArray());
            }

            ResultIterator iterator = api.getResultIterator();
            if (iterator != null) {
                try {
                    int word = TessBaseAPI.PageIteratorLevel.RIL_WORD;
                    int textLine = TessBaseAPI.PageIteratorLevel.RIL_TEXTLINE;
                    var lines = new HashMap<String, Integer>();
                    iterator.begin();
                    do {
                        String text = iterator.getUTF8Text(word);
                        int[] box = iterator.getBoundingBox(word);
                        if (text == null || text.trim().isEmpty() || box == null) {
                            continue;
                        }
                        words.getJSONArray("text").put(text);
                        words.getJSONArray("conf").put(iterator.confidence(word));
                        words.getJSONArray("left").put(box[0]);
                        words.getJSONArray("top").put(box[1]);
                        words.getJSONArray("width").put(box[2] - box[0]);
                        words.getJSONArray("height").put(box[3] - box[1]);
                        int[] lineBox = iterator.getBoundingBox(textLine);
                        if (lineBox == null) {
                            words.getJSONArray("ocr_line").put(JSONObject.NULL);
                        } else {
                            String lineKey = Arrays.toString(lineBox);
                            words.getJSONArray("ocr_line").put(
                                    lines.computeIfAbsent(lineKey, ignored -> lines.size()));
                        }
                    } while (iterator.next(word));
                } finally {
                    iterator.delete();
                }
            }
            return words.toString();
        } finally {
            api.recycle();
            image.recycle();
        }
    }
}
