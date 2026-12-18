import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:mobile_scanner/mobile_scanner.dart';
import 'package:open_filex/open_filex.dart';
import 'app_logic.dart';

const int currentBuild = int.fromEnvironment('APP_BUILD', defaultValue: 0);
const int httpPort = 8765;
const int discoveryPort = 8766;

void main() {
  runApp(const PhoneMirrorRemoteApp());
}

class PhoneMirrorRemoteApp extends StatelessWidget {
  const PhoneMirrorRemoteApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Phone Mirror Pro',
      debugShowCheckedModeBanner: false,
      theme: ThemeData.dark().copyWith(
        scaffoldBackgroundColor: const Color(0xFF0F172A),
        colorScheme: const ColorScheme.dark(
          primary: Color(0xFF10B981),
          secondary: Color(0xFF38BDF8),
        ),
      ),
      home: const MainShell(),
    );
  }
}

class MainShell extends StatefulWidget {
  const MainShell({super.key});

  @override
  State<MainShell> createState() => _MainShellState();
}

class _MainShellState extends State<MainShell> {
  final TextEditingController _ipController = TextEditingController(text: '192.168.137.1');

  int _tabIndex = 0;
  String _status = 'Searching for laptop on Wi-Fi...';
  String _laptopName = '';
  String _updateStatus = 'Tap "Check & Update Now" to see the latest version.';
  String _latestTag = '';
  String _releaseNotes = '';
  String _releaseDate = '';
  int _apkSizeBytes = 0;
  bool _updateBannerVisible = false;
  double? _downloadProgress;
  double? _transferProgress;
  String _transferStats = '';
  bool _checkingUpdate = false;
  bool _loading = false;
  bool _pickingFile = false;
  bool _transferActive = false;
  bool _cancelRequested = false;
  bool _turnOffScreen = false;
  String _audioMode = 'phone';
  String _quality = '720p';
  List<Map<String, dynamic>> _laptopFiles = [];
  List<Map<String, dynamic>> _transferHistory = [];
  List<Map<String, dynamic>> _releaseHistory = [];

  @override
  void initState() {
    super.initState();
    _loadSavedPrefs();
    _autoDiscoverLaptop();
    _checkForUpdate(autoDownload: false);
  }

  @override
  void dispose() {
    _ipController.dispose();
    super.dispose();
  }

  void _safeSetState(VoidCallback fn) {
    if (mounted) setState(fn);
  }

  bool _hasValidIp() {
    if (!AppLogic.isValidHost(_ipController.text)) {
      _safeSetState(() => _status = 'Please enter a valid laptop IP or tap Auto-Find.');
      return false;
    }
    return true;
  }

  String get _baseUrl => AppLogic.buildBaseUrl(_ipController.text, port: httpPort);

  Future<void> _loadSavedPrefs() async {
    try {
      final f = File('${Directory.systemTemp.path}/last_laptop_ip.txt');
      if (await f.exists()) {
        final saved = (await f.readAsString()).trim();
        if (AppLogic.isValidHost(saved)) {
          _ipController.text = saved;
        }
      }
      final pf = File('${Directory.systemTemp.path}/mirror_prefs.json');
      if (await pf.exists()) {
        final prefs = jsonDecode(await pf.readAsString()) as Map<String, dynamic>;
        _safeSetState(() {
          final mode = (prefs['audio_mode'] as String?) ??
              (((prefs['audio'] as bool?) ?? false) ? 'laptop' : 'phone');
          if (mode == 'phone' || mode == 'laptop' || mode == 'both') {
            _audioMode = mode;
          }
          _turnOffScreen = (prefs['turn_off_screen'] as bool?) ?? false;
          final q = (prefs['quality'] as String?) ?? '720p';
          if (q == '480p' || q == '720p' || q == '1080p') _quality = q;
        });
      }
    } catch (_) {}
  }

  Future<void> _saveMirrorPrefs() async {
    try {
      final pf = File('${Directory.systemTemp.path}/mirror_prefs.json');
      await pf.writeAsString(jsonEncode({
        'audio': _audioMode != 'phone',
        'audio_mode': _audioMode,
        'turn_off_screen': _turnOffScreen,
        'quality': _quality,
      }));
    } catch (_) {}
  }

  Future<void> _applySettingsIfMirroring() async {
    if (!AppLogic.isValidHost(_ipController.text)) return;
    try {
      final ping = await _getJson('/ping');
      if (ping != null && ping['mirroring'] == true) {
        await _connectMirror();
      }
    } catch (_) {}
  }

  Future<void> _saveLastIp(String ip) async {
    try {
      final f = File('${Directory.systemTemp.path}/last_laptop_ip.txt');
      await f.writeAsString(ip.trim());
    } catch (_) {}
  }

  Future<void> _autoDiscoverLaptop() async {
    _safeSetState(() => _status = 'Scanning Wi-Fi for laptop...');
    RawDatagramSocket? socket;
    var found = false;
    try {
      socket = await RawDatagramSocket.bind(InternetAddress.anyIPv4, 0);
      socket.broadcastEnabled = true;
      final query = utf8.encode('DISCOVER_PHONE_MIRROR');
      socket.send(query, InternetAddress('255.255.255.255'), discoveryPort);

      try {
        final interfaces = await NetworkInterface.list(type: InternetAddressType.IPv4);
        for (final iface in interfaces) {
          for (final addr in iface.addresses) {
            final parts = addr.address.split('.');
            if (parts.length == 4) {
              final bcast = '${parts[0]}.${parts[1]}.${parts[2]}.255';
              socket.send(query, InternetAddress(bcast), discoveryPort);
            }
          }
        }
      } catch (_) {}

      final completer = Completer<void>();
      late StreamSubscription<RawSocketEvent> sub;
      sub = socket.listen((event) {
        if (event == RawSocketEvent.read) {
          final dg = socket?.receive();
          if (dg != null) {
            try {
              final info = jsonDecode(utf8.decode(dg.data)) as Map<String, dynamic>;
              final ip = info['ip'] as String?;
              final name = info['name'] as String? ?? 'Laptop';
              if (ip != null && ip.isNotEmpty) {
                found = true;
                _saveLastIp(ip);
                _safeSetState(() {
                  _ipController.text = ip;
                  _laptopName = name;
                  _status = 'Found $name ($ip)! Ready to connect.';
                });
                if (!completer.isCompleted) completer.complete();
              }
            } catch (_) {}
          }
        }
      });

      await completer.future.timeout(const Duration(seconds: 2), onTimeout: () {});
      await sub.cancel();
    } catch (_) {
    } finally {
      socket?.close();
    }

    if (!found) {
      final currentIp = _ipController.text.trim();
      for (final probeIp in {if (currentIp.isNotEmpty) currentIp, '192.168.137.1'}) {
        try {
          final client = HttpClient()..connectionTimeout = const Duration(seconds: 1);
          final req = await client.getUrl(Uri.parse('http://$probeIp:$httpPort/ping'));
          final res = await req.close();
          if (res.statusCode == 200) {
            final body = await res.transform(utf8.decoder).join();
            final info = jsonDecode(body) as Map<String, dynamic>;
            final name = info['name'] as String? ?? 'Laptop';
            found = true;
            _saveLastIp(probeIp);
            _safeSetState(() {
              _ipController.text = probeIp;
              _laptopName = name;
              _status = 'Connected to $name ($probeIp)!';
            });
            client.close();
            break;
          }
          client.close();
        } catch (_) {}
      }
      if (!found) {
        _safeSetState(() => _status = 'Auto-find timed out. Enter IP or Scan QR.');
      }
    }
  }

  Future<void> _checkForUpdate({bool autoDownload = true}) async {
    _safeSetState(() {
      _checkingUpdate = true;
      if (autoDownload) _updateStatus = 'Checking GitHub Releases...';
    });
    try {
      final client = HttpClient()..connectionTimeout = const Duration(seconds: 6);
      final req = await client.getUrl(
        Uri.parse('https://api.github.com/repos/SeeramGiridhar/PC-PHONE-/releases?per_page=30'),
      );
      req.headers.set('User-Agent', 'PhoneMirrorRemote');
      final res = await req.close();
      if (res.statusCode != 200) {
        if (autoDownload) {
          _safeSetState(() => _updateStatus = 'No releases found yet (HTTP ${res.statusCode}).');
        }
        client.close();
        return;
      }

      final body = await res.transform(utf8.decoder).join();
      final releases = (jsonDecode(body) as List).cast<Map<String, dynamic>>();
      if (releases.isEmpty) {
        if (autoDownload) {
          _safeSetState(() => _updateStatus = 'No releases published yet.');
        }
        client.close();
        return;
      }

      final data = releases.first;
      final tag = (data['tag_name'] as String?) ?? '';
      final notes = (data['body'] as String?) ?? 'No release notes provided.';
      final pubDate = AppLogic.formatReleaseDateTime((data['published_at'] as String?) ?? '');
      final assets = (data['assets'] as List?) ?? [];
      final apkAsset = assets.cast<Map<String, dynamic>>().firstWhere(
            (a) => (a['name'] as String? ?? '').endsWith('.apk'),
            orElse: () => {},
          );
      final apkSize = (apkAsset['size'] as int?) ?? 0;

      final historyItems = releases.map((rel) {
        final rAssets = (rel['assets'] as List?) ?? [];
        final rApk = rAssets.cast<Map<String, dynamic>>().firstWhere(
              (a) => (a['name'] as String? ?? '').endsWith('.apk'),
              orElse: () => {},
            );
        return <String, dynamic>{
          'tag': (rel['tag_name'] as String?) ?? '',
          'date': AppLogic.formatReleaseDateTime((rel['published_at'] as String?) ?? ''),
          'size': (rApk['size'] as int?) ?? 0,
          'notes': ((rel['body'] as String?) ?? '').trim(),
        };
      }).toList();

      final hasUpdate = AppLogic.isNewerRelease(tag, currentBuild);
      _safeSetState(() {
        _latestTag = tag;
        _releaseNotes = notes;
        _releaseDate = pubDate;
        _apkSizeBytes = apkSize;
        _releaseHistory = historyItems;
        _updateBannerVisible = hasUpdate;
      });

      if (hasUpdate && !autoDownload) {
        _safeSetState(() => _updateStatus = 'Update $tag available! Tap "Check & Update Now" to install.');
        client.close();
        return;
      }

      if (hasUpdate && autoDownload) {
        final downloadUrl = apkAsset['browser_download_url'] as String?;
        if (downloadUrl != null && mounted) {
          _safeSetState(() {
            _status = 'Downloading update $tag...';
            _updateStatus = 'Downloading $tag (${AppLogic.formatBytesMb(apkSize)})...';
            _downloadProgress = 0.0;
          });
          final apkReq = await client.getUrl(Uri.parse(downloadUrl));
          final apkRes = await apkReq.close();
          if (apkRes.statusCode != 200) {
            _safeSetState(() {
              _updateStatus = 'Download failed (HTTP ${apkRes.statusCode}).';
              _downloadProgress = null;
            });
            client.close();
            return;
          }
          final file = File('${Directory.systemTemp.path}/phone-mirror-update.apk');
          final sink = file.openWrite();
          var received = 0;
          final total = apkRes.contentLength > 0 ? apkRes.contentLength : apkSize;
          await for (final chunk in apkRes) {
            sink.add(chunk);
            received += chunk.length;
            if (total > 0) {
              _safeSetState(() {
                _downloadProgress = (received / total).clamp(0.0, 1.0);
                _updateStatus =
                    'Downloading $tag: ${AppLogic.formatBytesMb(received)} / ${AppLogic.formatBytesMb(total)}';
              });
            }
          }
          await sink.flush();
          await sink.close();
          _safeSetState(() {
            _status = 'Opening installer for $tag...';
            _updateStatus = 'Downloaded $tag! Opening Android installer...';
            _downloadProgress = 1.0;
          });
          final openRes = await OpenFilex.open(file.path);
          if (openRes.type != ResultType.done) {
            _safeSetState(() => _updateStatus = 'Allow "Install unknown apps" to update (${openRes.message}).');
          }
        }
      } else {
        _safeSetState(() {
          _updateStatus = 'You are on the latest version (v1.0.$currentBuild).';
          _downloadProgress = null;
        });
      }
      client.close();
    } catch (e) {
      if (autoDownload) {
        _safeSetState(() => _updateStatus = 'Update check failed: $e');
      }
    } finally {
      _safeSetState(() => _checkingUpdate = false);
    }
  }

  Future<Map<String, dynamic>?> _getJson(String path) async {
    final client = HttpClient()..connectionTimeout = const Duration(seconds: 4);
    try {
      final req = await client.getUrl(Uri.parse('$_baseUrl$path'));
      final res = await req.close();
      final body = await res.transform(utf8.decoder).join();
      if (res.statusCode == 200) {
        return jsonDecode(body) as Map<String, dynamic>;
      }
    } finally {
      client.close();
    }
    return null;
  }

  Future<void> _postJson(String path, Map<String, dynamic> payload) async {
    final client = HttpClient()..connectionTimeout = const Duration(seconds: 3);
    try {
      final req = await client.postUrl(Uri.parse('$_baseUrl$path'));
      req.headers.contentType = ContentType.json;
      req.write(jsonEncode(payload));
      await req.close();
    } finally {
      client.close();
    }
  }

  Future<void> _connectMirror() async {
    if (!_hasValidIp()) return;
    _safeSetState(() {
      _loading = true;
      _status = 'Connecting wirelessly...';
    });
    try {
      final path = AppLogic.buildConnectPath(
        turnOffScreen: _turnOffScreen,
        audio: _audioMode != 'phone',
        audioMode: _audioMode,
        quality: _quality,
      );
      final res = await _getJson(path);
      if (res != null) _saveLastIp(_ipController.text);
      _safeSetState(() => _status = res != null ? 'Mirroring started on laptop!' : 'Laptop did not respond.');
    } catch (e) {
      _safeSetState(() => _status = 'Connection failed: $e');
    } finally {
      _safeSetState(() => _loading = false);
    }
  }

  Future<void> _disconnectMirror() async {
    if (!_hasValidIp()) return;
    try {
      await _getJson('/disconnect');
      _safeSetState(() => _status = 'Mirroring stopped.');
    } catch (e) {
      _safeSetState(() => _status = 'Disconnect failed: $e');
    }
  }

  Future<void> _scanQr() async {
    final scanned = await Navigator.push<String>(
      context,
      MaterialPageRoute(builder: (_) => const QrScannerScreen()),
    );
    if (scanned != null && scanned.startsWith('http')) {
      final uri = Uri.tryParse(scanned);
      if (uri != null && uri.host.isNotEmpty) {
        _ipController.text = uri.host;
        _saveLastIp(uri.host);
      }
      await _connectMirror();
    }
  }

  void _addHistoryEntry({
    required String direction,
    required String name,
    required int sizeBytes,
    required double speedMbps,
    required String statusText,
  }) {
    _safeSetState(() {
      _transferHistory.insert(0, {
        'direction': direction,
        'name': name,
        'size': sizeBytes,
        'speed_mbps': speedMbps,
        'status': statusText,
      });
      if (_transferHistory.length > 20) {
        _transferHistory = _transferHistory.sublist(0, 20);
      }
    });
  }

  Future<void> _sendFileToLaptop() async {
    if (!_hasValidIp() || _transferActive || _pickingFile) return;
    FilePickerResult? picked;
    _safeSetState(() => _pickingFile = true);
    try {
      picked = await FilePicker.platform.pickFiles();
    } catch (e) {
      _safeSetState(() => _status = 'File picker error: $e');
      return;
    } finally {
      _safeSetState(() => _pickingFile = false);
    }
    if (picked == null || picked.files.isEmpty || picked.files.single.path == null) return;
    final file = File(picked.files.single.path!);
    final name = picked.files.single.name;
    final totalSize = await file.length();

    _cancelRequested = false;
    _safeSetState(() {
      _transferActive = true;
      _transferProgress = 0.0;
      _transferStats = 'Checking resume status for $name...';
      _status = 'Preparing $name (${AppLogic.formatBytesMb(totalSize)})...';
    });

    final client = HttpClient()..connectionTimeout = const Duration(seconds: 10);
    var sentSinceResume = 0;
    final sw = Stopwatch()..start();

    try {
      var offset = 0;
      try {
        final stRes = await _getJson(
          '/upload/status?filename=${Uri.encodeComponent(name)}&size=$totalSize',
        );
        offset = (stRes?['offset'] as int?) ?? 0;
      } catch (_) {}

      if (offset >= totalSize && totalSize > 0) {
        offset = 0;
      }

      final remaining = totalSize - offset;
      _safeSetState(() {
        _transferProgress = totalSize > 0 ? offset / totalSize : 0.0;
        _transferStats = offset > 0
            ? 'Resuming $name from ${AppLogic.formatBytesMb(offset)} / ${AppLogic.formatBytesMb(totalSize)}'
            : 'Uploading $name (0.0 / ${AppLogic.formatBytesMb(totalSize)})';
      });

      final req = await client.postUrl(Uri.parse('$_baseUrl/upload'));
      req.headers.set('X-Filename', Uri.encodeComponent(name));
      req.headers.set('X-Offset', offset.toString());
      req.headers.set('X-Total-Size', totalSize.toString());
      req.headers.set('Content-Length', remaining.toString());

      var lastUiTick = 0;
      await for (final chunk in file.openRead(offset)) {
        if (_cancelRequested) {
          client.close(force: true);
          _safeSetState(() {
            _transferStats = 'Paused at ${AppLogic.formatBytesMb(offset + sentSinceResume)}. Tap Send again to resume.';
            _status = 'Upload paused.';
          });
          _addHistoryEntry(
            direction: '↑',
            name: name,
            sizeBytes: totalSize,
            speedMbps: 0.0,
            statusText: 'Paused',
          );
          return;
        }
        req.add(chunk);
        sentSinceResume += chunk.length;
        final elapsedMs = sw.elapsedMilliseconds;
        if (elapsedMs - lastUiTick >= 250) {
          lastUiTick = elapsedMs;
          await req.flush();
          final totalSent = offset + sentSinceResume;
          final mbPerSec = elapsedMs > 0 ? (sentSinceResume / (1024 * 1024)) / (elapsedMs / 1000) : 0.0;
          final pct = totalSize > 0 ? ((totalSent / totalSize) * 100).toStringAsFixed(0) : '100';
          _safeSetState(() {
            _transferProgress = totalSize > 0 ? (totalSent / totalSize).clamp(0.0, 1.0) : 1.0;
            _transferStats =
                '↑ ${AppLogic.formatBytesMb(totalSent)} / ${AppLogic.formatBytesMb(totalSize)} ($pct%) • ${mbPerSec.toStringAsFixed(1)} MB/s';
          });
        }
      }

      final res = await req.close();
      final body = await res.transform(utf8.decoder).join();
      final elapsedSec = sw.elapsedMilliseconds > 0 ? sw.elapsedMilliseconds / 1000 : 1.0;
      final avgSpeed = (sentSinceResume / (1024 * 1024)) / elapsedSec;

      if (res.statusCode == 200) {
        _saveLastIp(_ipController.text);
        var verifiedText = 'Saved';
        try {
          final respData = jsonDecode(body) as Map<String, dynamic>;
          final remoteHash = (respData['sha256'] as String?) ?? '';
          final localHash = await AppLogic.sha256File(file);
          if (remoteHash.isNotEmpty && (localHash.isEmpty || localHash == remoteHash)) {
            verifiedText = 'Verified ✔';
          } else if (remoteHash.isNotEmpty && localHash != remoteHash) {
            verifiedText = 'Hash mismatch';
          }
        } catch (_) {}

        _safeSetState(() {
          _transferProgress = 1.0;
          _transferStats =
              '↑ $name (${AppLogic.formatBytesMb(totalSize)}) • ${avgSpeed.toStringAsFixed(1)} MB/s • $verifiedText';
          _status = 'Sent $name ($verifiedText)!';
        });
        _addHistoryEntry(
          direction: '↑',
          name: name,
          sizeBytes: totalSize,
          speedMbps: double.parse(avgSpeed.toStringAsFixed(1)),
          statusText: verifiedText,
        );
      } else {
        _safeSetState(() {
          _transferStats = 'Paused/Failed (HTTP ${res.statusCode}). Tap Send again to resume.';
          _status = 'Upload interrupted. Tap Send again to resume.';
        });
      }
    } catch (e) {
      if (!_cancelRequested) {
        _safeSetState(() {
          _transferStats = 'Paused ($e). Pick same file again to resume!';
          _status = 'Upload paused: $e';
        });
      }
    } finally {
      client.close();
      _safeSetState(() => _transferActive = false);
    }
  }

  Future<void> _refreshLaptopFiles() async {
    if (!_hasValidIp()) return;
    try {
      final res = await _getJson('/files');
      final list = (res?['files'] as List?)?.cast<Map<String, dynamic>>() ?? [];
      _safeSetState(() {
        _laptopFiles = list;
        _status = list.isEmpty ? 'No files shared from laptop yet.' : 'Found ${list.length} shared file(s).';
      });
    } catch (e) {
      _safeSetState(() => _status = 'Could not load laptop files: $e');
    }
  }

  Future<void> _downloadLaptopFile(Map<String, dynamic> fileMeta) async {
    if (!_hasValidIp() || _transferActive) return;
    final name = (fileMeta['name'] as String?) ?? '';
    final totalSize = (fileMeta['size'] as int?) ?? 0;
    final expectedHash = (fileMeta['sha256'] as String?) ?? '';
    final safeName = AppLogic.sanitizeLocalFilename(name);

    _cancelRequested = false;
    _safeSetState(() {
      _transferActive = true;
      _transferProgress = 0.0;
      _transferStats = 'Preparing download for $safeName...';
      _status = 'Downloading $safeName...';
    });

    final partFile = File('${Directory.systemTemp.path}/$safeName.part');
    final finalFile = File('${Directory.systemTemp.path}/$safeName');
    var existingOffset = 0;
    if (await partFile.exists()) {
      final len = await partFile.length();
      if (len > 0 && (totalSize == 0 || len < totalSize)) {
        existingOffset = len;
      } else {
        await partFile.delete();
      }
    }

    final client = HttpClient()..connectionTimeout = const Duration(seconds: 10);
    final sw = Stopwatch()..start();
    var receivedNow = 0;

    try {
      final req = await client.getUrl(Uri.parse('$_baseUrl/files/${Uri.encodeComponent(name)}'));
      if (existingOffset > 0) {
        req.headers.set('Range', 'bytes=$existingOffset-');
      }
      final res = await req.close();
      if (res.statusCode != 200 && res.statusCode != 206) {
        _safeSetState(() {
          _transferStats = 'Download failed (HTTP ${res.statusCode}).';
          _status = 'Download failed (HTTP ${res.statusCode}).';
        });
        return;
      }

      final resumeActive = res.statusCode == 206 && existingOffset > 0;
      if (!resumeActive) {
        existingOffset = 0;
      }
      final sink = partFile.openWrite(mode: resumeActive ? FileMode.append : FileMode.write);
      var lastUiTick = 0;

      await for (final chunk in res) {
        if (_cancelRequested) {
          await sink.flush();
          await sink.close();
          client.close(force: true);
          final savedSoFar = existingOffset + receivedNow;
          _safeSetState(() {
            _transferStats = 'Paused at ${AppLogic.formatBytesMb(savedSoFar)}. Tap Download to resume.';
            _status = 'Download paused.';
          });
          return;
        }
        sink.add(chunk);
        receivedNow += chunk.length;
        final elapsedMs = sw.elapsedMilliseconds;
        if (elapsedMs - lastUiTick >= 250) {
          lastUiTick = elapsedMs;
          final totalGot = existingOffset + receivedNow;
          final mbPerSec = elapsedMs > 0 ? (receivedNow / (1024 * 1024)) / (elapsedMs / 1000) : 0.0;
          final pct = totalSize > 0 ? ((totalGot / totalSize) * 100).toStringAsFixed(0) : '100';
          _safeSetState(() {
            _transferProgress = totalSize > 0 ? (totalGot / totalSize).clamp(0.0, 1.0) : null;
            _transferStats =
                '↓ ${AppLogic.formatBytesMb(totalGot)} / ${AppLogic.formatBytesMb(totalSize)} ($pct%) • ${mbPerSec.toStringAsFixed(1)} MB/s';
          });
        }
      }
      await sink.flush();
      await sink.close();

      if (await finalFile.exists()) {
        await finalFile.delete();
      }
      await partFile.rename(finalFile.path);

      final elapsedSec = sw.elapsedMilliseconds > 0 ? sw.elapsedMilliseconds / 1000 : 1.0;
      final avgSpeed = (receivedNow / (1024 * 1024)) / elapsedSec;
      var verifiedText = 'Saved';
      if (expectedHash.isNotEmpty) {
        final actualHash = await AppLogic.sha256File(finalFile);
        if (actualHash.isEmpty || actualHash == expectedHash) {
          verifiedText = 'Verified ✔';
        } else {
          verifiedText = 'Hash mismatch';
        }
      }

      _safeSetState(() {
        _transferProgress = 1.0;
        _transferStats =
            '↓ $safeName (${AppLogic.formatBytesMb(totalSize)}) • ${avgSpeed.toStringAsFixed(1)} MB/s • $verifiedText';
        _status = 'Downloaded $safeName ($verifiedText)! Opening...';
      });
      _addHistoryEntry(
        direction: '↓',
        name: safeName,
        sizeBytes: totalSize,
        speedMbps: double.parse(avgSpeed.toStringAsFixed(1)),
        statusText: verifiedText,
      );
      await OpenFilex.open(finalFile.path);
    } catch (e) {
      if (!_cancelRequested) {
        _safeSetState(() {
          _transferStats = 'Download paused ($e). Tap Download again to resume.';
          _status = 'Download error: $e';
        });
      }
    } finally {
      client.close();
      _safeSetState(() => _transferActive = false);
    }
  }

  Future<void> _sendClipboard() async {
    if (!_hasValidIp()) return;
    final data = await Clipboard.getData(Clipboard.kTextPlain);
    final text = data?.text ?? '';
    if (text.isEmpty) {
      _safeSetState(() => _status = 'Phone clipboard is empty.');
      return;
    }
    try {
      await _postJson('/clipboard', {'text': text});
      _safeSetState(() => _status = 'Clipboard sent to laptop!');
    } catch (e) {
      _safeSetState(() => _status = 'Clipboard error: $e');
    }
  }

  Future<void> _pullClipboard() async {
    if (!_hasValidIp()) return;
    try {
      final res = await _getJson('/clipboard');
      final text = res?['text'] as String? ?? '';
      if (text.isNotEmpty) {
        await Clipboard.setData(ClipboardData(text: text));
        _safeSetState(() => _status = 'Laptop clipboard copied to phone!');
      } else {
        _safeSetState(() => _status = 'Laptop clipboard is empty.');
      }
    } catch (e) {
      _safeSetState(() => _status = 'Clipboard error: $e');
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        backgroundColor: const Color(0xFF0F172A),
        elevation: 0,
        title: const Text('Phone Mirror Pro', style: TextStyle(fontWeight: FontWeight.bold)),
        actions: [
          IconButton(
            icon: const Icon(Icons.radar),
            tooltip: 'Auto-Find Laptop',
            onPressed: _autoDiscoverLaptop,
          ),
          IconButton(
            icon: const Icon(Icons.qr_code_scanner),
            tooltip: 'Scan QR',
            onPressed: _scanQr,
          ),
        ],
      ),
      body: Column(
        children: [
          if (_updateBannerVisible)
            InkWell(
              onTap: () => _safeSetState(() => _tabIndex = 2),
              child: Container(
                width: double.infinity,
                margin: const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
                padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                decoration: BoxDecoration(
                  color: const Color(0xFF065F46),
                  borderRadius: BorderRadius.circular(8),
                ),
                child: Row(
                  children: [
                    const Icon(Icons.system_update, size: 18, color: Colors.white),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        'Update $_latestTag available • Tap to view & install',
                        style: const TextStyle(fontSize: 12, fontWeight: FontWeight.bold, color: Colors.white),
                      ),
                    ),
                    IconButton(
                      padding: EdgeInsets.zero,
                      constraints: const BoxConstraints(),
                      icon: const Icon(Icons.close, size: 16, color: Colors.white70),
                      onPressed: () => _safeSetState(() => _updateBannerVisible = false),
                    ),
                  ],
                ),
              ),
            ),
          Container(
            width: double.infinity,
            margin: const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
            decoration: BoxDecoration(
              color: const Color(0xFF1E293B),
              borderRadius: BorderRadius.circular(8),
            ),
            child: Text(_status, style: const TextStyle(fontSize: 12, color: Color(0xFF38BDF8))),
          ),
          Expanded(
            child: IndexedStack(
              index: _tabIndex,
              children: [
                _buildConnectTab(),
                _buildShareTab(),
                _buildUpdatesTab(),
              ],
            ),
          ),
        ],
      ),
      bottomNavigationBar: BottomNavigationBar(
        type: BottomNavigationBarType.fixed,
        backgroundColor: const Color(0xFF1E293B),
        selectedItemColor: const Color(0xFF10B981),
        unselectedItemColor: const Color(0xFF94A3B8),
        currentIndex: _tabIndex,
        onTap: (i) => setState(() => _tabIndex = i),
        items: const [
          BottomNavigationBarItem(icon: Icon(Icons.cast_connected), label: 'Mirror'),
          BottomNavigationBarItem(icon: Icon(Icons.swap_horiz), label: 'Share'),
          BottomNavigationBarItem(icon: Icon(Icons.system_update), label: 'Updates'),
        ],
      ),
    );
  }

  Widget _buildConnectTab() {
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        TextField(
          controller: _ipController,
          keyboardType: TextInputType.number,
          decoration: InputDecoration(
            labelText: _laptopName.isNotEmpty ? 'Laptop IP ($_laptopName)' : 'Laptop IP Address',
            filled: true,
            fillColor: const Color(0xFF1E293B),
            border: OutlineInputBorder(borderRadius: BorderRadius.circular(10), borderSide: BorderSide.none),
            suffixIcon: IconButton(icon: const Icon(Icons.refresh), onPressed: _autoDiscoverLaptop),
          ),
        ),
        const SizedBox(height: 12),
        Card(
          color: const Color(0xFF1E293B),
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
          child: Column(
            children: [
              SwitchListTile(
                title: const Text('Turn off phone screen'),
                subtitle: const Text('Saves battery while mirroring', style: TextStyle(fontSize: 12)),
                value: _turnOffScreen,
                onChanged: (v) {
                  setState(() => _turnOffScreen = v);
                  _saveMirrorPrefs();
                  _applySettingsIfMirroring();
                },
              ),
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    const Text('Audio Output', style: TextStyle(fontSize: 16)),
                    const SizedBox(height: 2),
                    Text(
                      _audioMode == 'phone'
                          ? 'Phone Only: Reels/videos stay on Phone (Laptop silent)'
                          : _audioMode == 'laptop'
                              ? 'Laptop Only: Sound plays on Laptop (Phone silent)'
                              : 'Both: Sound plays on Phone + Laptop',
                      style: const TextStyle(fontSize: 12, color: Color(0xFF94A3B8)),
                    ),
                    const SizedBox(height: 8),
                    SegmentedButton<String>(
                      segments: const [
                        ButtonSegment(value: 'phone', label: Text('Phone Only')),
                        ButtonSegment(value: 'laptop', label: Text('Laptop')),
                        ButtonSegment(value: 'both', label: Text('Both')),
                      ],
                      selected: {_audioMode},
                      onSelectionChanged: (s) {
                        setState(() => _audioMode = s.first);
                        _saveMirrorPrefs();
                        _applySettingsIfMirroring();
                      },
                    ),
                  ],
                ),
              ),
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    const Text('Video Quality', style: TextStyle(fontSize: 16)),
                    const SizedBox(height: 8),
                    SegmentedButton<String>(
                      segments: const [
                        ButtonSegment(value: '480p', label: Text('480p')),
                        ButtonSegment(value: '720p', label: Text('720p')),
                        ButtonSegment(value: '1080p', label: Text('1080p')),
                      ],
                      selected: {_quality},
                      onSelectionChanged: (s) {
                        setState(() => _quality = s.first);
                        _saveMirrorPrefs();
                        _applySettingsIfMirroring();
                      },
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
        const SizedBox(height: 16),
        Row(
          children: [
            Expanded(
              child: ElevatedButton.icon(
                onPressed: _loading ? null : _connectMirror,
                icon: const Icon(Icons.bolt),
                label: const Text('Connect', style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
                style: ElevatedButton.styleFrom(
                  backgroundColor: const Color(0xFF10B981),
                  foregroundColor: Colors.white,
                  padding: const EdgeInsets.symmetric(vertical: 15),
                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                ),
              ),
            ),
            const SizedBox(width: 10),
            ElevatedButton.icon(
              onPressed: _disconnectMirror,
              icon: const Icon(Icons.stop),
              label: const Text('Stop', style: TextStyle(fontSize: 15, fontWeight: FontWeight.bold)),
              style: ElevatedButton.styleFrom(
                backgroundColor: const Color(0xFFEF4444),
                foregroundColor: Colors.white,
                padding: const EdgeInsets.symmetric(vertical: 15, horizontal: 18),
                shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
              ),
            ),
          ],
        ),
      ],
    );
  }

  Widget _buildShareTab() {
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        Row(
          children: [
            Expanded(
              child: ElevatedButton.icon(
                onPressed: (_transferActive || _pickingFile) ? null : _sendFileToLaptop,
                icon: const Icon(Icons.upload_file),
                label: const Text('Send File / Video (Resumable)', style: TextStyle(fontWeight: FontWeight.bold)),
                style: ElevatedButton.styleFrom(
                  backgroundColor: const Color(0xFF2563EB),
                  foregroundColor: Colors.white,
                  padding: const EdgeInsets.symmetric(vertical: 15),
                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                ),
              ),
            ),
            if (_transferActive) ...[
              const SizedBox(width: 8),
              ElevatedButton.icon(
                onPressed: () => _cancelRequested = true,
                icon: const Icon(Icons.pause),
                label: const Text('Pause'),
                style: ElevatedButton.styleFrom(
                  backgroundColor: const Color(0xFFF59E0B),
                  foregroundColor: Colors.black,
                  padding: const EdgeInsets.symmetric(vertical: 15, horizontal: 12),
                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                ),
              ),
            ],
          ],
        ),
        if (_transferProgress != null || _transferStats.isNotEmpty) ...[
          const SizedBox(height: 10),
          Card(
            color: const Color(0xFF1E293B),
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(_transferStats, style: const TextStyle(fontSize: 12, color: Color(0xFF38BDF8))),
                  if (_transferProgress != null) ...[
                    const SizedBox(height: 8),
                    LinearProgressIndicator(
                      value: _transferProgress,
                      backgroundColor: const Color(0xFF0F172A),
                      color: const Color(0xFF10B981),
                    ),
                  ],
                ],
              ),
            ),
          ),
        ],
        const SizedBox(height: 10),
        Row(
          children: [
            Expanded(
              child: ElevatedButton.icon(
                onPressed: _sendClipboard,
                icon: const Icon(Icons.content_paste_go),
                label: const Text('Send Clipboard'),
                style: ElevatedButton.styleFrom(
                  backgroundColor: const Color(0xFF1E293B),
                  foregroundColor: Colors.white,
                  padding: const EdgeInsets.symmetric(vertical: 13),
                ),
              ),
            ),
            const SizedBox(width: 10),
            Expanded(
              child: ElevatedButton.icon(
                onPressed: _pullClipboard,
                icon: const Icon(Icons.content_copy),
                label: const Text('Get Clipboard'),
                style: ElevatedButton.styleFrom(
                  backgroundColor: const Color(0xFF1E293B),
                  foregroundColor: Colors.white,
                  padding: const EdgeInsets.symmetric(vertical: 13),
                ),
              ),
            ),
          ],
        ),
        const SizedBox(height: 16),
        Row(
          mainAxisAlignment: MainAxisAlignment.spaceBetween,
          children: [
            const Text('Files from Laptop', style: TextStyle(fontSize: 15, fontWeight: FontWeight.bold)),
            TextButton.icon(
              onPressed: _refreshLaptopFiles,
              icon: const Icon(Icons.refresh, size: 18),
              label: const Text('Refresh'),
            ),
          ],
        ),
        ..._laptopFiles.map((f) => Card(
              color: const Color(0xFF1E293B),
              child: ListTile(
                title: Text(f['name'] as String? ?? ''),
                subtitle: Text(AppLogic.formatBytesMb((f['size'] as int?) ?? 0)),
                trailing: IconButton(
                  icon: const Icon(Icons.download, color: Color(0xFF10B981)),
                  onPressed: _transferActive ? null : () => _downloadLaptopFile(f),
                ),
              ),
            )),
        if (_transferHistory.isNotEmpty) ...[
          const SizedBox(height: 16),
          const Text('Recent Transfers', style: TextStyle(fontSize: 15, fontWeight: FontWeight.bold)),
          const SizedBox(height: 6),
          ..._transferHistory.map((h) => Card(
                color: const Color(0xFF1E293B),
                child: ListTile(
                  dense: true,
                  leading: Text(
                    h['direction'] as String? ?? '•',
                    style: const TextStyle(fontSize: 18, color: Color(0xFF38BDF8)),
                  ),
                  title: Text(h['name'] as String? ?? '', maxLines: 1, overflow: TextOverflow.ellipsis),
                  subtitle: Text(
                    '${AppLogic.formatBytesMb((h['size'] as int?) ?? 0)} • ${h['speed_mbps']} MB/s • ${h['status']}',
                    style: const TextStyle(fontSize: 11, color: Color(0xFF94A3B8)),
                  ),
                ),
              )),
        ],
      ],
    );
  }

  Widget _buildUpdatesTab() {
    return ListView(
      padding: const EdgeInsets.all(20),
      children: [
        Card(
          color: const Color(0xFF1E293B),
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text('App Updates', style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold)),
                const SizedBox(height: 10),
                Text('Installed Version: v1.0.$currentBuild', style: const TextStyle(color: Color(0xFFCBD5E1))),
                const SizedBox(height: 4),
                Text(
                  'Latest on GitHub: ${_latestTag.isEmpty ? "Not checked" : _latestTag}'
                  '${_releaseDate.isNotEmpty ? " ($_releaseDate)" : ""}'
                  '${_apkSizeBytes > 0 ? " • ${AppLogic.formatBytesMb(_apkSizeBytes)}" : ""}',
                  style: const TextStyle(color: Color(0xFF38BDF8)),
                ),
                const SizedBox(height: 10),
                Text(_updateStatus, style: const TextStyle(fontSize: 13, color: Color(0xFF94A3B8))),
                if (_downloadProgress != null) ...[
                  const SizedBox(height: 10),
                  LinearProgressIndicator(
                    value: _downloadProgress,
                    backgroundColor: const Color(0xFF0F172A),
                    color: const Color(0xFF10B981),
                  ),
                ],
              ],
            ),
          ),
        ),
        const SizedBox(height: 14),
        ElevatedButton.icon(
          onPressed: _checkingUpdate ? null : () => _checkForUpdate(autoDownload: true),
          icon: const Icon(Icons.system_update_alt),
          label: Text(
            _checkingUpdate ? 'Checking...' : 'Check & Update Now',
            style: const TextStyle(fontSize: 16, fontWeight: FontWeight.bold),
          ),
          style: ElevatedButton.styleFrom(
            backgroundColor: const Color(0xFF10B981),
            foregroundColor: Colors.white,
            padding: const EdgeInsets.symmetric(vertical: 15),
            shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
          ),
        ),
        if (_releaseNotes.isNotEmpty) ...[
          const SizedBox(height: 16),
          Card(
            color: const Color(0xFF1E293B),
            shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text(
                    "Latest Release Details",
                    style: TextStyle(fontSize: 15, fontWeight: FontWeight.bold, color: Color(0xFFF8FAFC)),
                  ),
                  const SizedBox(height: 8),
                  Text(
                    _releaseNotes,
                    style: const TextStyle(fontSize: 13, color: Color(0xFFCBD5E1), height: 1.45),
                  ),
                ],
              ),
            ),
          ),
        ],
        const SizedBox(height: 16),
        Card(
          color: const Color(0xFF1E293B),
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: const [
                Text(
                  'All Features in Phone Mirror Pro',
                  style: TextStyle(fontSize: 15, fontWeight: FontWeight.bold, color: Color(0xFFF8FAFC)),
                ),
                SizedBox(height: 8),
                Text(
                  '• Wireless Screen Mirror (480p / 720p / 1080p @ 60fps, Zero Buffer)\n'
                  '• Auto-Find Laptop on Wi-Fi + QR Scanner + Last IP Memory\n'
                  '• Smart Audio Routing: Phone Only / Laptop Only / Both\n'
                  '• Turn Off Phone Screen (-S) & Keep Awake (--stay-awake)\n'
                  '• Resumable File & Video Transfer (Pause / Resume + Speed MB/s)\n'
                  '• SHA-256 Integrity Check (Verified ✔) & Recent Transfer History\n'
                  '• Two-way Clipboard Sync & In-App Signed Auto-Updates',
                  style: TextStyle(fontSize: 12, color: Color(0xFFCBD5E1), height: 1.5),
                ),
              ],
            ),
          ),
        ),
        const SizedBox(height: 16),
        const Text(
          'Full Version History (Latest → v1.0.1)',
          style: TextStyle(fontSize: 15, fontWeight: FontWeight.bold, color: Color(0xFFF8FAFC)),
        ),
        const SizedBox(height: 8),
        ..._releaseHistory.map((rel) => Card(
              color: const Color(0xFF1E293B),
              margin: const EdgeInsets.only(bottom: 8),
              child: Padding(
                padding: const EdgeInsets.all(12),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        Text(
                          rel['tag'] as String? ?? '',
                          style: const TextStyle(fontWeight: FontWeight.bold, color: Color(0xFF10B981)),
                        ),
                        Text(
                          '${rel['date']} • ${AppLogic.formatBytesMb((rel['size'] as int?) ?? 0)}',
                          style: const TextStyle(fontSize: 11, color: Color(0xFF38BDF8)),
                        ),
                      ],
                    ),
                    if ((rel['notes'] as String? ?? '').isNotEmpty) ...[
                      const SizedBox(height: 6),
                      Text(
                        rel['notes'] as String,
                        style: const TextStyle(fontSize: 12, color: Color(0xFFCBD5E1), height: 1.4),
                      ),
                    ],
                  ],
                ),
              ),
            )),
        const Card(
          color: Color(0xFF1E293B),
          child: Padding(
            padding: EdgeInsets.all(12),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    Text('v1.0.1 – v1.0.4 (Initial Builds)', style: TextStyle(fontWeight: FontWeight.bold, color: Color(0xFF94A3B8))),
                    Text('16 Dec 2026', style: TextStyle(fontSize: 11, color: Color(0xFF94A3B8))),
                  ],
                ),
                SizedBox(height: 6),
                Text(
                  '• One-click wireless ADB connect & scrcpy launcher\n'
                  '• Android companion APK with QR scanner & HTTP trigger\n'
                  '• Initial GitHub Actions CI APK build & auto-updater setup',
                  style: TextStyle(fontSize: 12, color: Color(0xFF94A3B8), height: 1.4),
                ),
              ],
            ),
          ),
        ),
      ],
    );
  }
}

class QrScannerScreen extends StatefulWidget {
  const QrScannerScreen({super.key});

  @override
  State<QrScannerScreen> createState() => _QrScannerScreenState();
}

class _QrScannerScreenState extends State<QrScannerScreen> {
  bool _handled = false;

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Scan Laptop QR')),
      body: MobileScanner(
        onDetect: (capture) {
          if (_handled || !mounted) return;
          for (final barcode in capture.barcodes) {
            final value = barcode.rawValue;
            if (value != null && value.startsWith('http')) {
              _handled = true;
              Navigator.pop(context, value);
              break;
            }
          }
        },
      ),
    );
  }
}
