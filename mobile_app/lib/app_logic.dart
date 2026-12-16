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
  }) {
    final off = turnOffScreen ? '1' : '0';
    final aud = audio ? '1' : '0';
    return '/connect?turn_off_screen=$off&audio=$aud&quality=$quality';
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

  static Map<String, int> scaleMouseDelta(double dx, double dy, {double factor = 1.8}) {
    return {
      'dx': (dx * factor).round(),
      'dy': (dy * factor).round(),
    };
  }

  static String formatBytesMb(int bytes) {
    if (bytes <= 0) return '0.0 MB';
    return '${(bytes / (1024 * 1024)).toStringAsFixed(1)} MB';
  }

  static String formatReleaseDate(String isoDate) {
    if (isoDate.trim().isEmpty) return '';
    return isoDate.split('T').first;
  }
}
