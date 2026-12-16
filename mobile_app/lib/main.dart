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
  final TextEditingController _kbController = TextEditingController();

  int _tabIndex = 0;
  String _status = 'Searching for laptop on Wi-Fi...';
  String _laptopName = '';
  String _updateStatus = 'Tap "Check for Updates" to see the latest version.';
  String _latestTag = '';
  String _releaseNotes = '';
  String _releaseDate = '';
  int _apkSizeBytes = 0;
  double? _downloadProgress;
  double? _uploadProgress;
  String _uploadStats = '';
  bool _checkingUpdate = false;
  bool _loading = false;
  bool _turnOffScreen = false;
  bool _audio = true;
  String _quality = '720p';
  List<Map<String, dynamic>> _laptopFiles = [];

  DateTime _lastMouseSent = DateTime.fromMillisecondsSinceEpoch(0);

  @override
  void initState() {
    super.initState();
    _loadSavedIp();
    _autoDiscoverLaptop();
    _checkForUpdate();
  }

  Future<void> _loadSavedIp() async {
    try {
      final f = File('${Directory.systemTemp.path}/last_laptop_ip.txt');
      if (await f.exists()) {
        final saved = (await f.readAsString()).trim();
        if (AppLogic.isValidHost(saved)) {
          _ipController.text = saved;
        }
      }
    } catch (_) {}
  }

  Future<void> _saveLastIp(String ip) async {
    try {
      final f = File('${Directory.systemTemp.path}/last_laptop_ip.txt');
      await f.writeAsString(ip.trim());
    } catch (_) {}
  }

  @override
  void dispose() {
    _ipController.dispose();
    _kbController.dispose();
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
      // Fallback probe for Windows Mobile Hotspot gateway (192.168.137.1)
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

  Future<void> _checkForUpdate({bool manual = false}) async {
    if (mounted) {
      setState(() {
        _checkingUpdate = true;
        if (manual) _updateStatus = 'Checking GitHub Releases...';
      });
    }
    try {
      final client = HttpClient()..connectionTimeout = const Duration(seconds: 6);
      final req = await client.getUrl(
        Uri.parse('https://api.github.com/repos/SeeramGiridhar/PC-PHONE-/releases/latest'),
      );
      req.headers.set('User-Agent', 'PhoneMirrorRemote');
      final res = await req.close();
      if (res.statusCode != 200) {
        if (mounted && manual) {
          setState(() => _updateStatus = 'No releases found yet (HTTP ${res.statusCode}).');
        }
        return;
      }

      final body = await res.transform(utf8.decoder).join();
      final data = jsonDecode(body) as Map<String, dynamic>;
      final tag = (data['tag_name'] as String?) ?? '';
      final notes = (data['body'] as String?) ?? 'No release notes provided.';
      final pubDate = AppLogic.formatReleaseDate((data['published_at'] as String?) ?? '');
      final assets = (data['assets'] as List?) ?? [];
      final apkAsset = assets.cast<Map<String, dynamic>>().firstWhere(
            (a) => (a['name'] as String? ?? '').endsWith('.apk'),
            orElse: () => {},
          );
      final apkSize = (apkAsset['size'] as int?) ?? 0;

      _safeSetState(() {
        _latestTag = tag;
        _releaseNotes = notes;
        _releaseDate = pubDate;
        _apkSizeBytes = apkSize;
      });

      if (AppLogic.isNewerRelease(tag, currentBuild)) {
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
      if (mounted && manual) {
        setState(() => _updateStatus = 'Update check failed: $e');
      }
    } finally {
      if (mounted) setState(() => _checkingUpdate = false);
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
        audio: _audio,
        quality: _quality,
      );
      final res = await _getJson(path);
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
      }
      await _connectMirror();
    }
  }

  Future<void> _sendFileToLaptop() async {
    if (!_hasValidIp()) return;
    FilePickerResult? picked;
    try {
      picked = await FilePicker.platform.pickFiles();
    } catch (e) {
      _safeSetState(() => _status = 'File picker error: $e');
      return;
    }
    if (picked == null || picked.files.isEmpty || picked.files.single.path == null) return;
    final file = File(picked.files.single.path!);
    final name = picked.files.single.name;
    final totalSize = await file.length();

    _safeSetState(() {
      _loading = true;
      _uploadProgress = 0.0;
      _uploadStats = 'Checking resume status for $name...';
      _status = 'Preparing $name (${AppLogic.formatBytesMb(totalSize)})...';
    });

    final client = HttpClient()..connectionTimeout = const Duration(seconds: 10);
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
        _uploadProgress = totalSize > 0 ? offset / totalSize : 0.0;
        _uploadStats = offset > 0
            ? 'Resuming $name from ${AppLogic.formatBytesMb(offset)} / ${AppLogic.formatBytesMb(totalSize)}'
            : 'Uploading $name (0.0 / ${AppLogic.formatBytesMb(totalSize)})';
      });

      final req = await client.postUrl(Uri.parse('$_baseUrl/upload'));
      req.headers.set('X-Filename', Uri.encodeComponent(name));
      req.headers.set('X-Offset', offset.toString());
      req.headers.set('X-Total-Size', totalSize.toString());
      req.headers.set('Content-Length', remaining.toString());

      var sentSinceResume = 0;
      final sw = Stopwatch()..start();
      var lastUiTick = 0;

      await for (final chunk in file.openRead(offset)) {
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
            _uploadProgress = totalSize > 0 ? (totalSent / totalSize).clamp(0.0, 1.0) : 1.0;
            _uploadStats =
                '${AppLogic.formatBytesMb(totalSent)} / ${AppLogic.formatBytesMb(totalSize)} ($pct%) • ${mbPerSec.toStringAsFixed(1)} MB/s';
          });
        }
      }

      final res = await req.close();
      final elapsedSec = sw.elapsedMilliseconds > 0 ? sw.elapsedMilliseconds / 1000 : 1.0;
      final avgSpeed = (sentSinceResume / (1024 * 1024)) / elapsedSec;
      if (res.statusCode == 200) {
        _saveLastIp(_ipController.text);
        _safeSetState(() {
          _uploadProgress = 1.0;
          _uploadStats =
              'Completed $name (${AppLogic.formatBytesMb(totalSize)}) • Avg ${avgSpeed.toStringAsFixed(1)} MB/s';
          _status = 'Sent $name to laptop Downloads!';
        });
      } else {
        _safeSetState(() {
          _uploadStats = 'Paused/Failed (HTTP ${res.statusCode}). Tap again to resume.';
          _status = 'Upload interrupted. Tap Send File again to resume.';
        });
      }
    } catch (e) {
      _safeSetState(() {
        _uploadStats = 'Paused ($e). Pick same file again to resume!';
        _status = 'Upload paused: $e';
      });
    } finally {
      client.close();
      _safeSetState(() => _loading = false);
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

  Future<void> _downloadLaptopFile(String name) async {
    if (!_hasValidIp()) return;
    final safeName = AppLogic.sanitizeLocalFilename(name);
    _safeSetState(() => _status = 'Downloading $safeName...');
    final client = HttpClient()..connectionTimeout = const Duration(seconds: 10);
    try {
      final req = await client.getUrl(Uri.parse('$_baseUrl/files/${Uri.encodeComponent(name)}'));
      final res = await req.close();
      if (res.statusCode != 200) {
        _safeSetState(() => _status = 'Download failed (HTTP ${res.statusCode}).');
        return;
      }
      final outFile = File('${Directory.systemTemp.path}/$safeName');
      await res.pipe(outFile.openWrite());
      _safeSetState(() => _status = 'Downloaded $safeName! Opening...');
      await OpenFilex.open(outFile.path);
    } catch (e) {
      _safeSetState(() => _status = 'Download error: $e');
    } finally {
      client.close();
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

  Future<void> _sendMedia(String action) async {
    if (!_hasValidIp()) return;
    try {
      await _postJson('/media', {'action': action});
    } catch (_) {}
  }

  Future<void> _fireMouse(Map<String, dynamic> body) async {
    if (!AppLogic.isValidHost(_ipController.text)) return;
    try {
      await _postJson('/mouse', body);
    } catch (_) {}
  }

  void _sendMouseMove(Offset delta) {
    final now = DateTime.now();
    if (now.difference(_lastMouseSent).inMilliseconds < 25) return;
    _lastMouseSent = now;
    _fireMouse(AppLogic.scaleMouseDelta(delta.dx, delta.dy));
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
                _buildRemoteTab(),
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
          BottomNavigationBarItem(icon: Icon(Icons.touch_app), label: 'Remote'),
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
                onChanged: (v) => setState(() => _turnOffScreen = v),
              ),
              SwitchListTile(
                title: const Text('Forward phone audio'),
                subtitle: const Text('Play phone audio on laptop', style: TextStyle(fontSize: 12)),
                value: _audio,
                onChanged: (v) => setState(() => _audio = v),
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
                      onSelectionChanged: (s) => setState(() => _quality = s.first),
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
        ElevatedButton.icon(
          onPressed: _loading ? null : _sendFileToLaptop,
          icon: const Icon(Icons.upload_file),
          label: const Text('Send File / Video (Resumable Wi-Fi)', style: TextStyle(fontWeight: FontWeight.bold)),
          style: ElevatedButton.styleFrom(
            backgroundColor: const Color(0xFF2563EB),
            foregroundColor: Colors.white,
            padding: const EdgeInsets.symmetric(vertical: 15),
            shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
          ),
        ),
        if (_uploadProgress != null || _uploadStats.isNotEmpty) ...[
          const SizedBox(height: 10),
          Card(
            color: const Color(0xFF1E293B),
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(_uploadStats, style: const TextStyle(fontSize: 12, color: Color(0xFF38BDF8))),
                  if (_uploadProgress != null) ...[
                    const SizedBox(height: 8),
                    LinearProgressIndicator(
                      value: _uploadProgress,
                      backgroundColor: const Color(0xFF0F172A),
                      color: const Color(0xFF10B981),
                    ),
                  ],
                ],
              ),
            ),
          ),
        ],
        const SizedBox(height: 12),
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
                subtitle: Text('${((f['size'] as int? ?? 0) / 1024).toStringAsFixed(1)} KB'),
                trailing: IconButton(
                  icon: const Icon(Icons.download, color: Color(0xFF10B981)),
                  onPressed: () => _downloadLaptopFile(f['name'] as String),
                ),
              ),
            )),
      ],
    );
  }

  Widget _buildRemoteTab() {
    return Padding(
      padding: const EdgeInsets.all(16),
      child: Column(
        children: [
          // Media Controls
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceEvenly,
            children: [
              IconButton(icon: const Icon(Icons.skip_previous), onPressed: () => _sendMedia('prev')),
              IconButton(icon: const Icon(Icons.play_arrow, size: 32, color: Color(0xFF10B981)), onPressed: () => _sendMedia('play_pause')),
              IconButton(icon: const Icon(Icons.skip_next), onPressed: () => _sendMedia('next')),
              IconButton(icon: const Icon(Icons.volume_down), onPressed: () => _sendMedia('vol_down')),
              IconButton(icon: const Icon(Icons.volume_off), onPressed: () => _sendMedia('mute')),
              IconButton(icon: const Icon(Icons.volume_up), onPressed: () => _sendMedia('vol_up')),
            ],
          ),
          const SizedBox(height: 8),
          // Keyboard Input
          Row(
            children: [
              Expanded(
                child: TextField(
                  controller: _kbController,
                  decoration: InputDecoration(
                    hintText: 'Type text to send to laptop...',
                    filled: true,
                    fillColor: const Color(0xFF1E293B),
                    contentPadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
                    border: OutlineInputBorder(borderRadius: BorderRadius.circular(8), borderSide: BorderSide.none),
                  ),
                ),
              ),
              const SizedBox(width: 8),
              ElevatedButton(
                onPressed: () async {
                  final txt = _kbController.text;
                  if (txt.isEmpty || !_hasValidIp()) return;
                  try {
                    await _postJson('/keyboard', {'text': txt});
                    _kbController.clear();
                    _safeSetState(() => _status = 'Text sent to laptop!');
                  } catch (e) {
                    _safeSetState(() => _status = 'Keyboard send failed: $e');
                  }
                },
                child: const Text('Send'),
              ),
              const SizedBox(width: 6),
              IconButton(
                tooltip: 'Backspace',
                icon: const Icon(Icons.backspace_outlined),
                onPressed: () async {
                  if (!_hasValidIp()) return;
                  try {
                    await _postJson('/keyboard', {'key': 'backspace'});
                  } catch (_) {}
                },
              ),
              IconButton(
                tooltip: 'Enter',
                icon: const Icon(Icons.keyboard_return),
                onPressed: () async {
                  if (!_hasValidIp()) return;
                  try {
                    await _postJson('/keyboard', {'key': 'enter'});
                  } catch (_) {}
                },
              ),
            ],
          ),
          const SizedBox(height: 10),
          // Wireless Touchpad
          Expanded(
            child: GestureDetector(
              onPanUpdate: (d) => _sendMouseMove(d.delta),
              onTap: () => _fireMouse({'click': 'left'}),
              onDoubleTap: () => _fireMouse({'click': 'right'}),
              child: Container(
                width: double.infinity,
                decoration: BoxDecoration(
                  color: const Color(0xFF1E293B),
                  borderRadius: BorderRadius.circular(14),
                  border: Border.all(color: const Color(0xFF334155)),
                ),
                child: const Center(
                  child: Text(
                    'Wireless Touchpad\nDrag to move • Tap = Left Click • Double Tap = Right Click',
                    textAlign: TextAlign.center,
                    style: TextStyle(color: Color(0xFF94A3B8), fontSize: 13),
                  ),
                ),
              ),
            ),
          ),
          const SizedBox(height: 10),
          Row(
            children: [
              Expanded(
                child: OutlinedButton(
                  onPressed: () => _fireMouse({'click': 'left'}),
                  child: const Text('Left Click'),
                ),
              ),
              const SizedBox(width: 6),
              Expanded(
                child: OutlinedButton(
                  onPressed: () => _fireMouse({'click': 'right'}),
                  child: const Text('Right Click'),
                ),
              ),
              const SizedBox(width: 6),
              IconButton(
                tooltip: 'Scroll Up',
                icon: const Icon(Icons.arrow_upward),
                onPressed: () => _fireMouse({'scroll': 3}),
              ),
              IconButton(
                tooltip: 'Scroll Down',
                icon: const Icon(Icons.arrow_downward),
                onPressed: () => _fireMouse({'scroll': -3}),
              ),
            ],
          ),
        ],
      ),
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
          onPressed: _checkingUpdate ? null : () => _checkForUpdate(manual: true),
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
                    "What's New & Issues Fixed",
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
