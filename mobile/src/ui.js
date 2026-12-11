// Small shared pieces, in the colours of the MediLink staff app.
import { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from 'react-native';

export const colors = {
  teal: '#087b70',
  tealDark: '#06695f',
  tealLight: '#ccfbf1',
  background: '#f8f7fd',
  lavender: '#f0f1ff',
  card: '#ffffff',
  border: '#e5e7ef',
  text: '#111827',
  muted: '#667085',
  danger: '#c92a2a',
  dangerSoft: '#fff0ef',
  amber: '#a15c07',
  amberSoft: '#fff7e6',
  violet: '#5b4bc4',
  violetSoft: '#efedff',
};

export function formatDate(value, withTime = true) {
  if (!value) return '';
  // The backend sends "2026-12-11 10:00:00.12+00"; make it ISO so every JS engine reads it.
  let iso = value;
  if (typeof value === 'string' && /\d[ T]\d/.test(value)) iso = value.replace(' ', 'T').replace(/([+-]\d\d)$/, '$1:00');
  else if (typeof value === 'string' && /^\d{4}-\d\d-\d\d$/.test(value)) iso = `${value}T00:00:00`;   // a date only: local midnight
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(value);
  return d.toLocaleString('en-IN', withTime
    ? { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }
    : { day: 'numeric', month: 'short', year: 'numeric' });
}

export function rupees(n) {
  return `₹${Number(n || 0).toLocaleString('en-IN', { maximumFractionDigits: 2 })}`;
}

// Loads data for a screen, with pull-to-refresh and an error message.
export function useLoad(load, deps = []) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [refreshing, setRefreshing] = useState(false);
  const run = useCallback(async (pulled = false) => {
    if (pulled) setRefreshing(true);
    try {
      setData(await load());
      setError(null);
    } catch (e) {
      setError(e.message);
    } finally {
      setRefreshing(false);
    }
  }, deps); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { run(); }, [run]);
  return { data, error, refreshing, reload: run };
}

export function Screen({ title, subtitle, refreshing, onRefresh, children }) {
  return (
    <ScrollView
      style={styles.screen}
      contentContainerStyle={styles.screenBody}
      refreshControl={onRefresh ? <RefreshControl refreshing={!!refreshing} onRefresh={() => onRefresh(true)} tintColor={colors.teal} /> : undefined}
    >
      {title ? <Text style={styles.title}>{title}</Text> : null}
      {subtitle ? <Text style={styles.subtitle}>{subtitle}</Text> : null}
      {children}
    </ScrollView>
  );
}

export function Loading({ error, onRetry }) {
  if (error) {
    return (
      <Card tone="danger">
        <Text style={styles.errorText}>{error}</Text>
        {onRetry ? <Button title="Try again" kind="secondary" onPress={() => onRetry()} /> : null}
      </Card>
    );
  }
  return <ActivityIndicator style={{ marginTop: 40 }} color={colors.teal} size="large" />;
}

export function Card({ title, right, tone, children, style }) {
  const toneStyle = tone === 'danger' ? styles.cardDanger : tone === 'teal' ? styles.cardTeal : null;
  return (
    <View style={[styles.card, toneStyle, style]}>
      {title || right ? (
        <View style={styles.cardHead}>
          {title ? <Text style={styles.cardTitle}>{title}</Text> : <View />}
          {right}
        </View>
      ) : null}
      {children}
    </View>
  );
}

export function Button({ title, onPress, kind = 'primary', disabled, busy }) {
  const secondary = kind === 'secondary';
  return (
    <Pressable
      accessibilityRole="button"
      onPress={onPress}
      disabled={disabled || busy}
      style={({ pressed }) => [
        styles.button,
        secondary && styles.buttonSecondary,
        (disabled || busy) && { opacity: 0.5 },
        pressed && { opacity: 0.8 },
      ]}
    >
      {busy ? <ActivityIndicator color={secondary ? colors.teal : '#fff'} />
        : <Text style={[styles.buttonText, secondary && { color: colors.teal }]}>{title}</Text>}
    </Pressable>
  );
}

const PILL = {
  teal: [colors.tealLight, colors.tealDark],
  danger: [colors.dangerSoft, colors.danger],
  amber: [colors.amberSoft, colors.amber],
  violet: [colors.violetSoft, colors.violet],
  grey: ['#eef0f4', colors.muted],
};

export function Pill({ text, tone = 'grey' }) {
  const [bg, fg] = PILL[tone] || PILL.grey;
  return (
    <View style={[styles.pill, { backgroundColor: bg }]}>
      <Text style={[styles.pillText, { color: fg }]}>{text}</Text>
    </View>
  );
}

export function Empty({ children }) {
  return <Text style={styles.empty}>{children}</Text>;
}

export const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.background },
  screenBody: { padding: 16, paddingBottom: 40, gap: 12, width: '100%', maxWidth: 640, alignSelf: 'center' },
  title: { fontSize: 26, fontWeight: '700', color: colors.text },
  subtitle: { fontSize: 14, color: colors.muted, marginTop: -6, marginBottom: 4 },
  card: { backgroundColor: colors.card, borderRadius: 16, borderWidth: 1, borderColor: colors.border, padding: 16, gap: 10 },
  cardDanger: { backgroundColor: colors.dangerSoft, borderColor: '#f5c2c0' },
  cardTeal: { backgroundColor: colors.teal, borderColor: colors.teal },
  cardHead: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  cardTitle: { fontSize: 16, fontWeight: '700', color: colors.text },
  body: { fontSize: 15, color: colors.text, lineHeight: 21 },
  muted: { fontSize: 13, color: colors.muted, lineHeight: 18 },
  errorText: { color: colors.danger, fontSize: 14 },
  button: { backgroundColor: colors.teal, borderRadius: 12, paddingVertical: 13, alignItems: 'center' },
  buttonSecondary: { backgroundColor: colors.card, borderWidth: 1, borderColor: colors.teal },
  buttonText: { color: '#fff', fontWeight: '700', fontSize: 15 },
  pill: { borderRadius: 999, paddingHorizontal: 10, paddingVertical: 4, alignSelf: 'flex-start' },
  pillText: { fontSize: 12, fontWeight: '700' },
  empty: { fontSize: 14, color: colors.muted, fontStyle: 'italic' },
  input: {
    borderWidth: 1, borderColor: colors.border, borderRadius: 12, paddingHorizontal: 14, paddingVertical: 12,
    fontSize: 16, color: colors.text, backgroundColor: '#fff',
  },
  row: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  divider: { height: 1, backgroundColor: colors.border },
});
