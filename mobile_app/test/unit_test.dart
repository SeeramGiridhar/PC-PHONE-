import 'package:flutter_test/flutter_test.dart';
import 'package:phone_mirror_remote/app_logic.dart';

void main() {
  group('AppLogic unit tests', () {
    test('isValidHost validates non-empty hosts without spaces', () {
      expect(AppLogic.isValidHost('192.168.137.1'), isTrue);
      expect(AppLogic.isValidHost(' 192.168.1.10 '), isTrue);
      expect(AppLogic.isValidHost(''), isFalse);
      expect(AppLogic.isValidHost('   '), isFalse);
      expect(AppLogic.isValidHost('192.168.1.1 bad'), isFalse);
    });

    test('buildBaseUrl builds clean HTTP base URL', () {
      expect(AppLogic.buildBaseUrl(' 192.168.137.1 '), 'http://192.168.137.1:8765');
    });

    test('buildConnectPath encodes mirroring options', () {
      expect(
        AppLogic.buildConnectPath(turnOffScreen: true, audio: false, quality: '720p'),
        '/connect?turn_off_screen=1&audio=0&quality=720p',
      );
      expect(
        AppLogic.buildConnectPath(turnOffScreen: false, audio: true, quality: '1080p'),
        '/connect?turn_off_screen=0&audio=1&quality=1080p',
      );
    });

    test('parseReleaseBuild and isNewerRelease compare GitHub tags', () {
      expect(AppLogic.parseReleaseBuild('v1.0.12'), 12);
      expect(AppLogic.parseReleaseBuild('invalid'), 0);
      expect(AppLogic.isNewerRelease('v1.0.12', 11), isTrue);
      expect(AppLogic.isNewerRelease('v1.0.12', 12), isFalse);
    });

    test('sanitizeLocalFilename strips paths safely', () {
      expect(AppLogic.sanitizeLocalFilename('../../photo.png'), 'photo.png');
      expect(AppLogic.sanitizeLocalFilename('C:\\temp\\doc.pdf'), 'doc.pdf');
      expect(AppLogic.sanitizeLocalFilename('   '), 'downloaded_file.bin');
    });

    test('scaleMouseDelta scales pointer movement', () {
      expect(AppLogic.scaleMouseDelta(10, -5), {'dx': 18, 'dy': -9});
    });

    test('formatBytesMb and formatReleaseDate format metadata cleanly', () {
      expect(AppLogic.formatBytesMb(31142707), '29.7 MB');
      expect(AppLogic.formatBytesMb(0), '0.0 MB');
      expect(AppLogic.formatReleaseDate('2026-12-16T09:33:00Z'), '2026-12-16');
      expect(AppLogic.formatReleaseDate(''), '');
    });
  });
}
