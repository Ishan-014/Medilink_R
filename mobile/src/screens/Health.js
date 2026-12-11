import { Text, View } from 'react-native';

import { api } from '../api';
import { Card, Empty, Loading, Pill, Screen, colors, formatDate, styles, useLoad } from '../ui';

function Chips({ items, tone, none }) {
  if (!items.length) return <Empty>{none}</Empty>;
  return (
    <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
      {items.map((t) => <Pill key={t} text={t} tone={tone} />)}
    </View>
  );
}

const FLAG = { high: ['danger', 'Above range'], low: ['amber', 'Below range'], normal: ['teal', 'In range'] };

export default function Health() {
  const { data, error, refreshing, reload } = useLoad(api.health);
  if (!data) return <Screen title="My health"><Loading error={error} onRetry={reload} /></Screen>;

  // newest result of each test first, older ones listed under it
  const byTest = {};
  for (const l of data.labs) (byTest[l.test_code] ||= []).push(l);

  return (
    <Screen title="My health" subtitle="Your record, as the hospital holds it." refreshing={refreshing} onRefresh={reload}>
      <Card title="Allergies" tone={data.allergies.length ? 'danger' : undefined}>
        <Chips items={data.allergies} tone="danger" none="No known allergies." />
      </Card>

      <Card title="Conditions">
        {data.diagnosis_summary ? <Text style={styles.muted}>{data.diagnosis_summary}</Text> : null}
        <Chips items={data.conditions} tone="violet" none="None recorded." />
      </Card>

      <Card title="Medicines">
        {data.medications.length ? data.medications.map((m) => (
          <View key={m} style={styles.row}>
            <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: colors.teal }} />
            <Text style={styles.body}>{m}</Text>
          </View>
        )) : <Empty>No medicines recorded.</Empty>}
        <Text style={styles.muted}>Do not stop or change a medicine without talking to your doctor.</Text>
      </Card>

      <Card title="Test results">
        {data.lab_summary ? <Text style={styles.muted}>{data.lab_summary}</Text> : null}
        {Object.keys(byTest).length === 0 ? <Empty>No test results yet.</Empty> : Object.values(byTest).map((rows, n) => {
          const [latest, ...older] = rows;
          const [tone, label] = FLAG[latest.flag] || FLAG.normal;
          return (
            <View key={latest.test_code} style={{ gap: 4 }}>
              {n > 0 ? <View style={[styles.divider, { marginBottom: 8 }]} /> : null}
              <View style={[styles.row, { justifyContent: 'space-between' }]}>
                <Text style={[styles.body, { fontWeight: '700' }]}>{latest.name}</Text>
                <Pill text={label} tone={tone} />
              </View>
              <Text style={styles.body}>
                <Text style={{ fontSize: 20, fontWeight: '800' }}>{latest.value}</Text> {latest.unit}
                <Text style={styles.muted}>   {formatDate(latest.taken_on, false)}</Text>
              </Text>
              {latest.about ? <Text style={styles.muted}>{latest.about}</Text> : null}
              {older.length ? (
                <Text style={styles.muted}>Before: {older.map((o) => `${o.value} on ${formatDate(o.taken_on, false)}`).join(', ')}</Text>
              ) : null}
            </View>
          );
        })}
      </Card>

      <Card title="Notes from your doctor">
        {data.notes.length ? data.notes.map((n) => (
          <View key={n.created_at} style={{ gap: 2 }}>
            <Text style={styles.muted}>{formatDate(n.created_at)}</Text>
            <Text style={styles.body}>{n.note}</Text>
          </View>
        )) : <Empty>No notes yet.</Empty>}
      </Card>

      <Text style={[styles.muted, { textAlign: 'center' }]}>{data.note}</Text>
    </Screen>
  );
}
