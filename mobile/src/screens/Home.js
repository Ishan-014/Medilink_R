import { Pressable, Text, View } from 'react-native';

import { api } from '../api';
import { Button, Card, Empty, Loading, Pill, Screen, colors, formatDate, rupees, styles, useLoad } from '../ui';

function Stat({ value, label, onPress }) {
  return (
    <Pressable onPress={onPress} style={{ flex: 1, backgroundColor: 'rgba(255,255,255,0.14)', borderRadius: 12, padding: 12 }}>
      <Text style={{ color: '#fff', fontSize: 26, fontWeight: '800' }}>{value}</Text>
      <Text style={{ color: '#e6fffb', fontSize: 12 }}>{label}</Text>
    </Pressable>
  );
}

export default function Home({ go, onSignOut }) {
  const { data, error, refreshing, reload } = useLoad(async () => {
    const [me, bills] = await Promise.all([api.me(), api.bills()]);
    return { me, bills };
  });
  if (!data) return <Screen><Loading error={error} onRetry={reload} /></Screen>;
  const { me, bills } = data;
  const a = me.activity;

  return (
    <Screen refreshing={refreshing} onRefresh={reload}>
      <View>
        <Text style={styles.muted}>Hello,</Text>
        <Text style={styles.title}>{me.name}</Text>
        <Text style={styles.muted}>{me.patient_id} · {me.department} · {me.assigned_doctor}</Text>
      </View>

      <Card tone="teal">
        <Text style={{ color: '#fff', fontWeight: '700', fontSize: 16 }}>Your record in the last {a.days} days</Text>
        <View style={{ flexDirection: 'row', gap: 8 }}>
          <Stat value={a.staff_views} label="times staff opened it" onPress={() => go('privacy')} />
          <Stat value={a.ai_reviews} label="AI reviews" onPress={() => go('privacy')} />
          <Stat value={a.ai_proposals} label="AI proposals" onPress={() => go('privacy')} />
        </View>
        <Pressable onPress={() => go('privacy')}>
          <Text style={{ color: '#e6fffb', fontSize: 13 }}>
            AI access: <Text style={{ fontWeight: '800', color: '#fff' }}>{me.ai_access ? 'allowed' : 'turned off'}</Text>. See who and why  ›
          </Text>
        </Pressable>
      </Card>

      <Card title="Next visit" right={<Pressable onPress={() => go('visits')}><Text style={{ color: colors.teal, fontWeight: '700' }}>Visits ›</Text></Pressable>}>
        {me.next_visit ? (
          <>
            <Text style={styles.body}>{me.next_visit.when_local}</Text>
            <Text style={styles.muted}>{me.next_visit.doctor}, {me.next_visit.department}</Text>
          </>
        ) : <Empty>No visit booked.</Empty>}
      </Card>

      <Card title="Bills" right={bills.owed_inr > 0 ? <Pill tone="amber" text={`${rupees(bills.owed_inr)} to pay`} /> : <Pill tone="teal" text="Nothing to pay" />}>
        {bills.invoices.length === 0 ? <Empty>No bills yet.</Empty> : bills.invoices.slice(0, 5).map((i) => (
          <View key={i.invoice_id} style={[styles.row, { justifyContent: 'space-between' }]}>
            <View style={{ flex: 1 }}>
              <Text style={styles.body}>{i.description}</Text>
              <Text style={styles.muted}>{formatDate(i.created_at, false)}</Text>
            </View>
            <View style={{ alignItems: 'flex-end', gap: 4 }}>
              <Text style={[styles.body, { fontWeight: '700' }]}>{rupees(i.amount_inr)}</Text>
              <Pill text={i.status} tone={i.status === 'paid' ? 'teal' : i.status === 'unpaid' ? 'amber' : 'grey'} />
            </View>
          </View>
        ))}
        {bills.owed_inr > 0 ? <Text style={styles.muted}>Pay at the reception desk.</Text> : null}
      </Card>

      <Button title="Sign out" kind="secondary" onPress={onSignOut} />
    </Screen>
  );
}
