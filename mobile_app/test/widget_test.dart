import 'package:flutter_test/flutter_test.dart';
import 'package:phone_mirror_remote/main.dart';

void main() {
  testWidgets('PhoneMirrorRemoteApp renders 3 clean tabs without Remote', (WidgetTester tester) async {
    await tester.pumpWidget(const PhoneMirrorRemoteApp());
    await tester.pump();

    expect(find.text('Phone Mirror Pro'), findsOneWidget);
    expect(find.text('Mirror'), findsOneWidget);
    expect(find.text('Share'), findsOneWidget);
    expect(find.text('Updates'), findsOneWidget);
    expect(find.text('Remote'), findsNothing);

    // Mirror tab controls
    expect(find.text('Turn off phone screen'), findsOneWidget);
    expect(find.text('Play Audio on Laptop'), findsOneWidget);
    expect(find.text('ON: Sound plays on Laptop'), findsOneWidget);
    await tester.tap(find.text('Play Audio on Laptop'));
    await tester.pump();
    expect(find.text('OFF: Sound stays on Phone (Reels/Videos)'), findsOneWidget);
    expect(find.text('480p'), findsOneWidget);
    expect(find.text('720p'), findsOneWidget);
    expect(find.text('1080p'), findsOneWidget);
    expect(find.text('Connect'), findsOneWidget);
    expect(find.text('Stop'), findsOneWidget);

    // Switch to Share tab
    await tester.tap(find.text('Share'));
    await tester.pump();
    expect(find.text('Send File / Video (Resumable)'), findsOneWidget);
    expect(find.text('Send Clipboard'), findsOneWidget);
    expect(find.text('Get Clipboard'), findsOneWidget);

    // Switch to Updates tab
    await tester.tap(find.text('Updates'));
    await tester.pump();
    expect(find.text('Check & Update Now'), findsOneWidget);

    // Drain auto-discovery timeout timer before test finishes
    await tester.pump(const Duration(seconds: 3));
  });
}
