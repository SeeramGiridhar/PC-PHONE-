import 'dart:io';
import 'package:flutter/material.dart';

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
  String _status = 'Ready. Tap Connect to mirror on laptop.';
  bool _loading = false;

  Future<void> _connectToLaptop() async {
    final ip = _ipController.text.trim();
    if (ip.isEmpty) {
      setState(() => _status = 'Please enter your laptop IP address.');
      return;
    }

    setState(() {
      _loading = true;
      _status = 'Sending connect signal to $ip:8765...';
    });

    try {
      final client = HttpClient()..connectionTimeout = const Duration(seconds: 4);
      final req = await client.getUrl(Uri.parse('http://$ip:8765/connect'));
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
                'One-tap wireless connect to your laptop',
                style: TextStyle(fontSize: 14, color: Color(0xFF94A3B8)),
              ),
              const SizedBox(height: 28),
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
              const SizedBox(height: 18),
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
