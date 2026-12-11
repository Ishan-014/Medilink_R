import { useState } from 'react';
import { KeyboardAvoidingView, Platform, Pressable, ScrollView, Text, TextInput, View } from 'react-native';

import { api } from '../api';
import { Button, Card, colors, styles } from '../ui';

export default function SignIn({ onSignedIn }) {
  const [who, setWho] = useState('');
  const [sent, setSent] = useState(null);         // { to, demo_code? }
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  async function sendCode() {
    setBusy(true);
    setError(null);
    try {
      setSent(await api.startLogin(who.trim()));
      setCode('');
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function verify() {
    setBusy(true);
    setError(null);
    try {
      const r = await api.verifyLogin(who.trim(), code.trim());
      await onSignedIn(r.access_token);
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  }

  return (
    <KeyboardAvoidingView style={{ flex: 1, backgroundColor: colors.background }} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <ScrollView contentContainerStyle={[styles.screenBody, { paddingTop: 48 }]} keyboardShouldPersistTaps="handled">
        <View style={{ alignItems: 'center', gap: 6, marginBottom: 12 }}>
          <View style={{ width: 64, height: 64, borderRadius: 20, backgroundColor: colors.teal, alignItems: 'center', justifyContent: 'center' }}>
            <Text style={{ color: '#fff', fontSize: 30, fontWeight: '800' }}>M</Text>
          </View>
          <Text style={styles.title}>MediLink</Text>
          <Text style={[styles.muted, { textAlign: 'center' }]}>Your record, your visits, and everyone who looked at them.</Text>
        </View>

        {!sent ? (
          <Card title="Sign in">
            <Text style={styles.muted}>Use the phone number or e-mail the hospital has for you. We will send you a 6-digit code.</Text>
            <TextInput
              style={styles.input}
              value={who}
              onChangeText={setWho}
              placeholder="Phone number or e-mail"
              autoCapitalize="none"
              autoComplete="tel"
              keyboardType={Platform.OS === 'web' ? 'default' : 'email-address'}
              onSubmitEditing={sendCode}
            />
            <Button title="Send me a code" onPress={sendCode} busy={busy} disabled={who.trim().length < 3} />
          </Card>
        ) : (
          <Card title="Enter your code">
            <Text style={styles.muted}>We sent a 6-digit code to {sent.to}. It works once, for 5 minutes.</Text>
            {sent.demo_code ? (
              <Pressable onPress={() => setCode(sent.demo_code)} style={{ backgroundColor: colors.amberSoft, borderRadius: 12, padding: 12 }}>
                <Text style={{ color: colors.amber, fontSize: 13 }}>
                  Demo mode, no SMS is sent. Your code is <Text style={{ fontWeight: '800' }}>{sent.demo_code}</Text>. Tap to fill it in.
                </Text>
              </Pressable>
            ) : null}
            <TextInput
              style={[styles.input, { fontSize: 24, letterSpacing: 8, textAlign: 'center' }]}
              value={code}
              onChangeText={(t) => setCode(t.replace(/\D/g, '').slice(0, 6))}
              placeholder="000000"
              keyboardType="number-pad"
              autoComplete="one-time-code"
              maxLength={6}
              onSubmitEditing={verify}
            />
            <Button title="Sign in" onPress={verify} busy={busy} disabled={code.length !== 6} />
            <Button title="Use a different number" kind="secondary" onPress={() => { setSent(null); setError(null); }} />
          </Card>
        )}

        {error ? <Card tone="danger"><Text style={styles.errorText}>{error}</Text></Card> : null}

        <Text style={[styles.muted, { textAlign: 'center' }]}>
          Demo patients: 9876500101 (Meera Nair), 9876500102 (Rohan Kapoor), 9876500001 (Aarav Sharma).
        </Text>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
