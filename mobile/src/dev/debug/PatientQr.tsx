import { Button, Typography } from 'heroui-native';
import { useRef, type ComponentRef } from 'react';
import { Platform, Share, View } from 'react-native';
import Svg, { Rect } from 'react-native-svg';
import { captureRef } from 'react-native-view-shot';
import { toQR } from 'toqr';

import { shortCode } from '../../storage';

// The paired wristband as a QR code (same content as the wristband page), so another phone in
// the nurse view can scan it from this screen, or it can be saved and uploaded there.
export function PatientQr({ code }: { code: string }) {
  const shot = useRef<ComponentRef<typeof View>>(null);
  const modules = toQR(code);
  const n = Math.sqrt(modules.length);
  const quiet = 4;
  const size = n + quiet * 2;

  async function share() {
    const uri = await captureRef(shot, { format: 'png', result: 'tmpfile' });
    // iOS: the share sheet offers "Uložit obrázek". Android shares files only via expo-sharing.
    await Share.share(Platform.OS === 'ios' ? { url: uri } : { message: code });
  }

  return (
    <View className="items-center gap-3">
      <View ref={shot} collapsable={false} className="items-center gap-1 bg-white p-3">
        <Svg width={220} height={220} viewBox={`0 0 ${size} ${size}`}>
          <Rect x={0} y={0} width={size} height={size} fill="#fff" />
          {Array.from(modules).map((dark, i) =>
            dark ? <Rect key={i} x={quiet + (i % n)} y={quiet + Math.floor(i / n)} width={1.02} height={1.02} fill="#000" /> : null,
          )}
        </Svg>
        <Typography type="body-xs" className="text-black">
          Náramek {shortCode(code)}
        </Typography>
      </View>
      <Button variant="secondary" size="sm" onPress={() => share().catch((e) => console.warn('QR share failed', e))}>
        <Button.Label>{Platform.OS === 'ios' ? 'Uložit / sdílet obrázek' : 'Sdílet kód'}</Button.Label>
      </Button>
    </View>
  );
}
