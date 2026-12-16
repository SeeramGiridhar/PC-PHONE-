import 'dart:convert';
import 'dart:io';
import 'package:flutter/material.dart';
import 'package:mobile_scanner/mobile_scanner.dart';
import 'package:open_filex/open_filex.dart';

const int currentBuild = int.fromEnvironment('APP_BUILD', defaultValue: 0);

void main() {
  runApp(const PhoneMirrorRemoteApp());
}

class PhoneMirrorRemoteApp extends StatelessWidget {
  const PhoneMirrorRemoteApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Phone Mirror Remote',
      debugShowCheckedModeBanner: false,
      theme: ThemeData.dark().copyWith(
        scaffoldBackgroundColor: const Color(0xFF0F172A),
      ),
      home: const HomeScreen(),
    );
  }
}

class HomeScreen extends StatefulWidget {
  const HomeScreen({super.key});

  @override
  State<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends State<HomeScreen> {
  final TextEditingController _ipController =
      TextEditingController(text: '192.168.137.1');
  String _status = 'Ready. Scan QR on laptop or tap Connect.';
  bool _loading = false;

  @override
  void initState() {
    super.initState();
    _checkForUpdate();
  }

  Future<void> _checkForUpdate() async {
    try {
      final client = HttpClient()..connectionTimeout = const Duration(seconds: 5);
      final req = await client.getUrl(
        Uri.parse('https://api.github.com/repos/SeeramGiridhar/PC-PHONE-/releases/latest'),
      );
      req.headers.set('User-Agent', 'PhoneMirrorRemote');
      final res = await req.close();
      if (res.statusCode != 200) return;

      final body = await res.transform(utf8.decoder).join();
      final data = jsonDecode(body) as Map<String, dynamic>;
      final tag = (data['tag_name'] as String?) ?? '';
      final latestBuild = int.tryParse(tag.split('.').last) ?? 0;

      if (latestBuild > currentBuild) {
        final assets = (data['assets'] as List?) ?? [];
        final apkAsset = assets.cast<Map<String, dynamic>>().firstWhere(
              (a) => (a['name'] as String? ?? '').endsWith('.apk'),
              orElse: () => {},
            );
        final downloadUrl = apkAsset['browser_download_url'] as String?;
        if (downloadUrl != null && mounted) {
          setState(() => _status = 'Downloading update $tag...');
          final apkReq = await client.getUrl(Uri.parse(downloadUrl));
          final apkRes = await apkReq.close();
          final file = File('${Directory.systemTemp.path}/phone-mirror-update.apk');
          await apkRes.pipe(file.openWrite());
          if (mounted) setState(() => _status = 'Opening installer for $tag...');
          await OpenFilex.open(file.path);
        }
      }
      client.close();
    } catch (_) {
      // Ignore update errors when offline or on hotspot without internet
    }
  }

  Future<void> _connectUrl(String url) async {
    setState(() {
      _loading = true;
      _status = 'Connecting to $url...';
    });

    try {
      final client = HttpClient()..connectionTimeout = const Duration(seconds: 4);
      final req = await client.getUrl(Uri.parse(url));
      final res = await req.close();
      if (res.statusCode == 200) {
        setState(() => _status = 'Connected! Check your laptop screen.');
      } else {
        setState(() => _status = 'Laptop responded with status ${res.statusCode}.');
      }
      client.close();
    } catch (e) {
      setState(() => _status = 'Could not reach laptop ($e). Make sure Phone Mirror is open on laptop.');
    } finally {
      setState(() => _loading = false);
    }
  }

  Future<void> _connectToLaptop() async {
    final ip = _ipController.text.trim();
    if (ip.isEmpty) {
      setState(() => _status = 'Please enter your laptop IP address.');
      return;
    }
    await _connectUrl('http://$ip:8765/connect');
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
      await _connectUrl(scanned);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: SafeArea(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              const Text(
                'Phone Mirror Remote',
                style: TextStyle(fontSize: 26, fontWeight: FontWeight.bold, color: Color(0xFFF8FAFC)),
              ),
              const SizedBox(height: 6),
              const Text(
                'Scan QR on laptop or tap Connect',
                style: TextStyle(fontSize: 14, color: Color(0xFF94A3B8)),
              ),
              const SizedBox(height: 24),
              ElevatedButton.icon(
                onPressed: _loading ? null : _scanQr,
                icon: const Icon(Icons.qr_code_scanner),
                label: const Text(
                  'Scan QR on Laptop',
                  style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold),
                ),
                style: ElevatedButton.styleFrom(
                  backgroundColor: const Color(0xFF2563EB),
                  foregroundColor: Colors.white,
                  padding: const EdgeInsets.symmetric(vertical: 16),
                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                ),
              ),
              const SizedBox(height: 18),
              TextField(
                controller: _ipController,
                keyboardType: TextInputType.number,
                style: const TextStyle(color: Color(0xFFF8FAFC)),
                decoration: InputDecoration(
                  labelText: 'Laptop IP Address',
                  labelStyle: const TextStyle(color: Color(0xFFCBD5E1)),
                  filled: true,
                  fillColor: const Color(0xFF1E293B),
                  border: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(10),
                    borderSide: BorderSide.none,
                  ),
                ),
              ),
              const SizedBox(height: 14),
              ElevatedButton(
                onPressed: _loading ? null : _connectToLaptop,
                style: ElevatedButton.styleFrom(
                  backgroundColor: const Color(0xFF10B981),
                  foregroundColor: Colors.white,
                  padding: const EdgeInsets.symmetric(vertical: 16),
                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                ),
                child: Text(
                  _loading ? 'Connecting...' : '⚡ Connect to Laptop',
                  style: const TextStyle(fontSize: 16, fontWeight: FontWeight.bold),
                ),
              ),
              const SizedBox(height: 20),
              Text(
                _status,
                style: const TextStyle(fontSize: 13, color: Color(0xFF38BDF8)),
              ),
            ],
          ),
        ),
      ),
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
          if (_handled) return;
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
