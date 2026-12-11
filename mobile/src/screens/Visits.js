import { useState } from 'react';
import { Pressable, Text, TextInput, View } from 'react-native';

import { api } from '../api';
import { Button, Card, Empty, Loading, Pill, Screen, colors, formatDate, styles, useLoad } from '../ui';

const STATUS = {
  pending: ['amber', 'Waiting for reception'], approved: ['teal', 'Booked'], rejected: ['danger', 'Not possible'],
  blocked: ['danger', 'Slot not free'], stale: ['grey', 'Out of date'], failed: ['danger', 'Could not book'],
};

export default function Visits() {
  const { data, error, refreshing, reload } = useLoad(async () => {
    const [visits, free] = await Promise.all([api.appointments(), api.slots()]);
    return { visits, free };
  });
  const [chosen, setChosen] = useState(null);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(null);     // [tone, text]

  if (!data) return <Screen title="Visits"><Loading error={error} onRetry={reload} /></Screen>;
  const { visits, free } = data;

  async function send() {
    setBusy(true);
    setMessage(null);
    try {
      await api.requestVisit(chosen.slot_id, reason);
      setMessage(['teal', 'Sent. Reception will confirm it, and you will see it under "Your requests".']);
      setChosen(null);
      setReason('');
      await reload();
    } catch (e) {
      setMessage(['danger', e.message]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Screen title="Visits" refreshing={refreshing} onRefresh={reload}>
      <Card title="Booked">
        {visits.upcoming.length ? visits.upcoming.map((v) => (
          <View key={v.slot_id} style={{ gap: 2 }}>
            <Text style={[styles.body, { fontWeight: '700' }]}>{v.when_local}</Text>
            <Text style={styles.muted}>{v.doctor}, {v.department}{v.reason ? ` · ${v.reason}` : ''}</Text>
          </View>
        )) : <Empty>No visits booked.</Empty>}
      </Card>

      {visits.requests.length ? (
        <Card title="Your requests">
          {visits.requests.map((r) => {
            const [tone, label] = STATUS[r.status] || ['grey', r.status];
            return (
              <View key={r.id} style={{ gap: 4 }}>
                <View style={[styles.row, { justifyContent: 'space-between' }]}>
                  <Text style={[styles.body, { flex: 1 }]}>{r.title}</Text>
                  <Pill tone={tone} text={label} />
                </View>
                <Text style={styles.muted}>
                  Asked {formatDate(r.created_at)}{r.decided_at ? ` · answered ${formatDate(r.decided_at)}` : ''}
                  {r.decision_note ? ` · "${r.decision_note}"` : ''}
                </Text>
              </View>
            );
          })}
        </Card>
      ) : null}

      <Card title="Ask for a visit">
        <Text style={styles.muted}>Free times in {free.department}. Pick one; reception confirms it before it is booked.</Text>
        {free.slots.length === 0 ? <Empty>No free times in the next days. Please call reception.</Empty> : (
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
            {free.slots.map((s) => {
              const on = chosen?.slot_id === s.slot_id;
              return (
                <Pressable
                  key={s.slot_id}
                  onPress={() => setChosen(on ? null : s)}
                  style={{
                    borderWidth: 1, borderRadius: 12, paddingVertical: 8, paddingHorizontal: 10,
                    borderColor: on ? colors.teal : colors.border, backgroundColor: on ? colors.tealLight : '#fff',
                  }}
                >
                  <Text style={{ fontWeight: '700', color: on ? colors.tealDark : colors.text }}>{s.when_local}</Text>
                  <Text style={{ fontSize: 12, color: colors.muted }}>{s.doctor}</Text>
                </Pressable>
              );
            })}
          </View>
        )}
        {chosen ? (
          <>
            <TextInput
              style={styles.input}
              value={reason}
              onChangeText={setReason}
              placeholder="Why do you want to come? (optional)"
              maxLength={200}
            />
            <Button title={`Ask for ${chosen.when_local}`} onPress={send} busy={busy} />
          </>
        ) : null}
        {message ? <Text style={{ color: message[0] === 'danger' ? colors.danger : colors.tealDark }}>{message[1]}</Text> : null}
      </Card>
    </Screen>
  );
}
