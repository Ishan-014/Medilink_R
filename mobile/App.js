// MediLink for patients: your record, your visits, and a clear view of who touched your data.
import { StatusBar } from 'expo-status-bar';
import { useEffect, useState } from 'react';
import { ActivityIndicator, Pressable, Text, View } from 'react-native';
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';

import { tokenStore, setApiToken, whenSignedOut } from './src/api';
import Health from './src/screens/Health';
import Home from './src/screens/Home';
import Privacy from './src/screens/Privacy';
import SignIn from './src/screens/SignIn';
import Visits from './src/screens/Visits';
import { colors } from './src/ui';

const TABS = [
  ['home', 'Home', '⌂'],
  ['health', 'My health', '♥'],
  ['visits', 'Visits', '◷'],
  ['privacy', 'Privacy', '◉'],
];

export default function App() {
  const [token, setToken] = useState(undefined);      // undefined: still reading the saved one
  const [tab, setTab] = useState('home');

  useEffect(() => {
    whenSignedOut(() => signOut());
    tokenStore.get().then((t) => { setApiToken(t || null); setToken(t || null); }).catch(() => setToken(null));
  }, []);

  async function signIn(t) {
    await tokenStore.set(t);
    setApiToken(t);
    setTab('home');
    setToken(t);
  }

  async function signOut() {
    await tokenStore.clear();
    setApiToken(null);
    setToken(null);
  }

  let body;
  if (token === undefined) body = <ActivityIndicator style={{ flex: 1 }} color={colors.teal} size="large" />;
  else if (!token) body = <SignIn onSignedIn={signIn} />;
  else {
    const screen = { home: <Home go={setTab} onSignOut={signOut} />, health: <Health />, visits: <Visits />, privacy: <Privacy /> }[tab];
    body = (
      <>
        <View style={{ flex: 1 }}>{screen}</View>
        <View style={{ flexDirection: 'row', borderTopWidth: 1, borderTopColor: colors.border, backgroundColor: '#fff' }}>
          {TABS.map(([key, label, icon]) => {
            const on = tab === key;
            return (
              <Pressable key={key} accessibilityRole="tab" accessibilityState={{ selected: on }} onPress={() => setTab(key)}
                style={{ flex: 1, alignItems: 'center', paddingVertical: 8 }}>
                <Text style={{ fontSize: 20, color: on ? colors.teal : colors.muted }}>{icon}</Text>
                <Text style={{ fontSize: 12, fontWeight: on ? '700' : '500', color: on ? colors.teal : colors.muted }}>{label}</Text>
              </Pressable>
            );
          })}
        </View>
      </>
    );
  }

  return (
    <SafeAreaProvider>
      <SafeAreaView style={{ flex: 1, backgroundColor: token ? '#fff' : colors.background }} edges={['top', 'bottom']}>
        <View style={{ flex: 1, backgroundColor: colors.background }}>{body}</View>
      </SafeAreaView>
      <StatusBar style="dark" />
    </SafeAreaProvider>
  );
}
