import 'dart:io';

class AppLogic {
  static bool isValidHost(String input) {
    final trimmed = input.trim();
    if (trimmed.isEmpty) return false;
    return !trimmed.contains(RegExp(r'\s'));
  }

  static String buildBaseUrl(String host, {int port = 8765}) {
    return 'http://${host.trim()}:$port';
  }

  static String buildConnectPath({
    required bool turnOffScreen,
    required bool audio,
    required String quality,
    String? audioMode,
  }) {
    final off = turnOffScreen ? '1' : '0';
    final mode = audioMode ?? (audio ? 'laptop' : 'phone');
    final aud = mode != 'phone' ? '1' : '0';
    return '/connect?turn_off_screen=$off&audio=$aud&audio_mode=$mode&quality=$quality';
  }

  static int parseReleaseBuild(String tag) {
    if (tag.trim().isEmpty) return 0;
    return int.tryParse(tag.trim().split('.').last) ?? 0;
  }

  static bool isNewerRelease(String tag, int currentBuild) {
    return parseReleaseBuild(tag) > currentBuild;
  }

  static String sanitizeLocalFilename(String name) {
    final base = name.split('/').last.split('\\').last.trim();
    return base.isEmpty ? 'downloaded_file.bin' : base;
  }

  static String formatBytesMb(int bytes) {
    if (bytes <= 0) return '0.0 MB';
    return '${(bytes / (1024 * 1024)).toStringAsFixed(1)} MB';
  }

  static String formatReleaseDate(String isoDate) {
    if (isoDate.trim().isEmpty) return '';
    return isoDate.split('T').first;
  }

  static String formatReleaseDateTime(String isoDate) {
    final parsed = DateTime.tryParse(isoDate.trim())?.toLocal();
    if (parsed == null) return formatReleaseDate(isoDate);
    const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    final mon = months[parsed.month - 1];
    final hour12 = parsed.hour == 0 ? 12 : (parsed.hour > 12 ? parsed.hour - 12 : parsed.hour);
    final amPm = parsed.hour >= 12 ? 'PM' : 'AM';
    final min = parsed.minute.toString().padLeft(2, '0');
    return '${parsed.day} $mon ${parsed.year}, $hour12:$min $amPm';
  }

  static String sha256Bytes(List<int> data) {
    const k = <int>[
      0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
      0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
      0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
      0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
      0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
      0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
      0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
      0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
    ];
    final h = <int>[
      0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
      0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
    ];

    final bitLen = data.length * 8;
    final padded = List<int>.from(data)..add(0x80);
    while ((padded.length % 64) != 56) {
      padded.add(0);
    }
    for (var shift = 56; shift >= 0; shift -= 8) {
      padded.add((bitLen >> shift) & 0xff);
    }

    int rotr(int x, int n) => ((x & 0xffffffff) >> n) | ((x << (32 - n)) & 0xffffffff);

    final w = List<int>.filled(64, 0);
    for (var chunkStart = 0; chunkStart < padded.length; chunkStart += 64) {
      for (var i = 0; i < 16; i++) {
        final o = chunkStart + i * 4;
        w[i] = (padded[o] << 24) | (padded[o + 1] << 16) | (padded[o + 2] << 8) | padded[o + 3];
      }
      for (var i = 16; i < 64; i++) {
        final s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ ((w[i - 15] & 0xffffffff) >> 3);
        final s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ ((w[i - 2] & 0xffffffff) >> 10);
        w[i] = (w[i - 16] + s0 + w[i - 7] + s1) & 0xffffffff;
      }

      var a = h[0], b = h[1], c = h[2], d = h[3];
      var e = h[4], f = h[5], g = h[6], hh = h[7];

      for (var i = 0; i < 64; i++) {
        final s1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
        final ch = (e & f) ^ ((~e & 0xffffffff) & g);
        final temp1 = (hh + s1 + ch + k[i] + w[i]) & 0xffffffff;
        final s0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
        final maj = (a & b) ^ (a & c) ^ (b & c);
        final temp2 = (s0 + maj) & 0xffffffff;

        hh = g;
        g = f;
        f = e;
        e = (d + temp1) & 0xffffffff;
        d = c;
        c = b;
        b = a;
        a = (temp1 + temp2) & 0xffffffff;
      }

      h[0] = (h[0] + a) & 0xffffffff;
      h[1] = (h[1] + b) & 0xffffffff;
      h[2] = (h[2] + c) & 0xffffffff;
      h[3] = (h[3] + d) & 0xffffffff;
      h[4] = (h[4] + e) & 0xffffffff;
      h[5] = (h[5] + f) & 0xffffffff;
      h[6] = (h[6] + g) & 0xffffffff;
      h[7] = (h[7] + hh) & 0xffffffff;
    }

    return h.map((v) => v.toRadixString(16).padLeft(8, '0')).join();
  }

  static Future<String> sha256File(File file) async {
    final len = await file.length();
    // For very large files (>150MB) on mobile UI thread, skip blocking hash; otherwise verify exact bytes
    if (len > 150 * 1024 * 1024) {
      return '';
    }
    final bytes = await file.readAsBytes();
    return sha256Bytes(bytes);
  }
}
