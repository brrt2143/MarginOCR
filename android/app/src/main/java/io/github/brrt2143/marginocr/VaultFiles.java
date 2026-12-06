package io.github.brrt2143.marginocr;

import android.content.ContentResolver;
import android.database.Cursor;
import android.net.Uri;
import android.provider.DocumentsContract;
import android.provider.DocumentsContract.Document;

import com.chaquo.python.Python;

import java.io.ByteArrayOutputStream;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.Arrays;
import java.util.Comparator;
import java.util.UUID;

final class VaultFiles {
    private static final long MAX_FILE_BYTES = 25L * 1024L * 1024L;
    private final ContentResolver resolver;
    private final Uri tree;

    VaultFiles(ContentResolver resolver, Uri tree) {
        this.resolver = resolver;
        this.tree = tree;
    }

    int export(Path staging) throws IOException {
        Uri root = DocumentsContract.buildDocumentUriUsingTree(tree, DocumentsContract.getTreeDocumentId(tree));
        int written = 0;
        try (var files = Files.walk(staging)) {
            var pending = files.filter(file -> Files.isRegularFile(file) && !Files.isSymbolicLink(file))
                    .filter(file -> isManagedFile(file.getFileName().toString()))
                    .sorted(Comparator.comparing(file -> file.getFileName().toString().endsWith(".md")));
            for (var iterator = pending.iterator(); iterator.hasNext(); ) {
                Path file = iterator.next();
                Path relative = staging.relativize(file);
                Uri target = root;
                for (int index = 0; index < relative.getNameCount() - 1; index++) {
                    target = directory(target, relative.getName(index).toString());
                }
                if (copy(target, file)) {
                    written++;
                }
            }
        }
        return written;
    }

    static boolean isManagedFile(String name) {
        return name.endsWith(".md") || name.endsWith(".jpg") || name.endsWith(".png");
    }

    private Uri directory(Uri parent, String name) throws IOException {
        Entry known = find(parent, name);
        if (known != null) {
            if (!Document.MIME_TYPE_DIR.equals(known.mime)) {
                throw new IOException("Hay un archivo donde MarginOCR necesita una carpeta.");
            }
            return known.uri;
        }
        return required(DocumentsContract.createDocument(resolver, parent, Document.MIME_TYPE_DIR, name));
    }

    private boolean copy(Uri directory, Path source) throws IOException {
        String name = source.getFileName().toString();
        if (Files.size(source) > MAX_FILE_BYTES) {
            throw new IOException("Un archivo exportado supera el límite permitido.");
        }
        byte[] prepared = Files.readAllBytes(source);
        boolean markdown = name.endsWith(".md");
        String backupName = markdown ? backupName(name) : null;
        Entry known = markdown ? recover(directory, name, backupName) : find(directory, name);
        byte[] existing = known == null ? null : read(known.uri);
        if (Arrays.equals(prepared, existing)) {
            return false;
        }
        if (existing != null) {
            if (!markdown) {
                throw new IOException("Ya existe un adjunto con datos diferentes.");
            }
            prepared = merge(existing, prepared);
            if (Arrays.equals(prepared, existing)) {
                return false;
            }
        }
        Uri temporary = required(DocumentsContract.createDocument(
                resolver, directory, "application/octet-stream", ".marginocr-" + UUID.randomUUID() + ".part"));
        Uri backup = null;
        boolean moved = false;
        try {
            try (OutputStream output = resolver.openOutputStream(temporary, "w")) {
                if (output == null) {
                    throw new IOException("No se puede escribir el archivo temporal.");
                }
                output.write(prepared);
            }
            if (!Arrays.equals(read(temporary), prepared)) {
                throw new IOException("El proveedor no guardó el archivo completo.");
            }

            Entry latest = find(directory, name);
            byte[] current = latest == null ? null : read(latest.uri);
            if (!Arrays.equals(existing, current)) {
                throw new IOException("La nota cambió durante la exportación.");
            }
            if (latest != null) {
                backup = required(DocumentsContract.renameDocument(resolver, latest.uri, backupName));
                Entry saved = find(directory, backupName);
                if (saved == null || !saved.uri.equals(backup)) {
                    throw new IOException("El proveedor no respetó el nombre del respaldo.");
                }
                if (!Arrays.equals(read(backup), existing)) {
                    throw new IOException("La nota cambió durante la exportación.");
                }
            }
            if (find(directory, name) != null) {
                throw new IOException("Apareció otro archivo en el destino durante la exportación.");
            }
            Uri result = required(DocumentsContract.renameDocument(resolver, temporary, name));
            moved = true;
            Entry confirmed = find(directory, name);
            if (confirmed == null || !confirmed.uri.equals(result) || !Arrays.equals(read(result), prepared)) {
                throw new IOException("No se pudo verificar la nota de destino. Se conservó su respaldo.");
            }
            if (backup != null) {
                if (!Arrays.equals(read(backup), existing)) {
                    throw new IOException("Se detectó una edición simultánea. Se conservó su respaldo.");
                }
                deleteBackup(backup);
            }
            return true;
        } catch (IOException | RuntimeException failure) {
            if (!moved && backup != null && find(directory, name) == null) {
                DocumentsContract.renameDocument(resolver, backup, name);
            }
            throw failure;
        } finally {
            if (!moved) {
                DocumentsContract.deleteDocument(resolver, temporary);
            }
        }
    }

    private Entry recover(Uri parent, String name, String backupName) throws IOException {
        Entry target = find(parent, name);
        Entry backup = find(parent, backupName);
        if (backup == null) {
            return target;
        }
        if (target == null) {
            Uri restored = required(DocumentsContract.renameDocument(resolver, backup.uri, name));
            Entry saved = find(parent, name);
            if (saved == null || !saved.uri.equals(restored)) {
                throw new IOException("No se pudo restaurar la nota de su respaldo.");
            }
            return saved;
        }
        // Retire an interrupted update only if the visible note kept the backup's manual content.
        byte[] existing = read(target.uri);
        if (!Arrays.equals(merge(read(backup.uri), existing), existing)) {
            throw new IOException("Hay cambios simultáneos en la nota y su respaldo.");
        }
        deleteBackup(backup.uri);
        return target;
    }

    private void deleteBackup(Uri backup) throws IOException {
        if (!DocumentsContract.deleteDocument(resolver, backup)) {
            throw new IOException("El proveedor no permitió retirar el respaldo.");
        }
    }

    private static String backupName(String name) {
        try {
            byte[] hash = MessageDigest.getInstance("SHA-256").digest(name.getBytes(StandardCharsets.UTF_8));
            return ".marginocr-backup-" + android.util.Base64.encodeToString(hash,
                    android.util.Base64.URL_SAFE | android.util.Base64.NO_PADDING | android.util.Base64.NO_WRAP);
        } catch (NoSuchAlgorithmException error) {
            throw new AssertionError(error);
        }
    }

    private static byte[] merge(byte[] existing, byte[] prepared) throws IOException {
        var module = Python.getInstance().getModule("marginocr_android");
        return module.callAttr("merge_export", utf8(existing), utf8(prepared))
                .toString().getBytes(StandardCharsets.UTF_8);
    }

    private Entry find(Uri parent, String name) throws IOException {
        var children = DocumentsContract.buildChildDocumentsUriUsingTree(
                tree, DocumentsContract.getDocumentId(parent));
        Entry result = null;
        try (Cursor cursor = resolver.query(children, new String[] {
                Document.COLUMN_DOCUMENT_ID, Document.COLUMN_DISPLAY_NAME, Document.COLUMN_MIME_TYPE
        }, null, null, null)) {
            if (cursor == null) {
                throw new FileNotFoundException("El proveedor no permite leer la carpeta seleccionada.");
            }
            while (cursor.moveToNext()) {
                if (name.equals(cursor.getString(1))) {
                    if (result != null) {
                        throw new IOException("La bóveda tiene archivos duplicados con el mismo nombre.");
                    }
                    result = new Entry(DocumentsContract.buildDocumentUriUsingTree(tree, cursor.getString(0)),
                            cursor.getString(2));
                }
            }
        }
        return result;
    }

    private byte[] read(Uri uri) throws IOException {
        try (InputStream input = resolver.openInputStream(uri);
             ByteArrayOutputStream result = new ByteArrayOutputStream()) {
            if (input == null) {
                throw new IOException("El documento no se pudo leer.");
            }
            byte[] buffer = new byte[64 * 1024];
            for (int size; (size = input.read(buffer)) != -1; ) {
                if (result.size() + (long) size > MAX_FILE_BYTES) {
                    throw new IOException("Un archivo en la bóveda supera el límite permitido.");
                }
                result.write(buffer, 0, size);
            }
            return result.toByteArray();
        }
    }

    private static String utf8(byte[] bytes) throws IOException {
        return StandardCharsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(bytes)).toString();
    }

    private static Uri required(Uri uri) throws IOException {
        if (uri == null) {
            throw new IOException("El proveedor no admite la operación de archivo solicitada.");
        }
        return uri;
    }

    private record Entry(Uri uri, String mime) {}
}
