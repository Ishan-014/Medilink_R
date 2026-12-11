import { useState } from 'react';
import { Pressable, Switch, Text, View } from 'react-native';

import { api } from '../api';
import { Button, Card, Empty, Loading, Screen, colors, formatDate, styles, useLoad } from '../ui';

// Who did it decides the colour and the badge letter.
const KINDS = {
  staff: { label: 'People', badge: 'P', bg: colors.lavender, fg: colors.violet },
  ai: { label: 'AI', badge: 'AI', bg: colors.amberSoft, fg: colors.amber },
  you: { label: 'You', badge: 'Y', bg: colors.tealLight, fg: colors.tealDark },
  system: { label: 'System', badge: 'S', bg: '#eef0f4', fg: colors.muted },
};
const FILTERS = [['all', 'All'], ['staff', 'People'], ['ai', 'AI'], ['you', 'You']];

function Item({ item }) {
  const k = KINDS[item.kind] || KINDS.system;
  return (
    <View style={{ flexDirection: 'row', gap: 12 }}>
      <View style={{ width: 34, height: 34, borderRadius: 17, backgroundColor: k.bg, alignItems: 'center', justifyContent: 'center' }}>
        <Text style={{ color: k.fg, fontWeight: '800', fontSize: 12 }}>{k.badge}</Text>
      </View>
      <View style={{ flex: 1, gap: 2 }}>
        <Text style={styles.body}>{item.title}</Text>
        {item.more ? <Text style={styles.muted}>{item.more}</Text> : null}
        <Text style={[styles.muted, { fontSize: 12 }]}>{formatDate(item.at)}</Text>
      </View>
    </View>
  );
}

export default function Privacy() {
  const { data, error, refreshing, reload } = useLoad(async () => {
    const [me, feed] = await Promise.all([api.me(), api.activity()]);
    return { aiAccess: me.ai_access, items: feed.items, done: feed.items.length < 100 };
  });
  const [filter, setFilter] = useState('all');
  const [saving, setSaving] = useState(false);
  const [more, setMore] = useState(null);       // extra pages: { items, done }
  const [saveError, setSaveError] = useState(null);

  if (!data) return <Screen title="Privacy"><Loading error={error} onRetry={reload} /></Screen>;

  const items = [...data.items, ...(more?.items || [])];
  const done = more ? more.done : data.done;
  const shown = filter === 'all' ? items : items.filter((i) => i.kind === filter);

  async function toggle(allowed) {
    setSaving(true);
    setSaveError(null);
    try {
      await api.setAiAccess(allowed);
      setMore(null);
      await reload();
    } catch (e) {
      setSaveError(e.message);
    } finally {
      setSaving(false);
    }
  }

  async function loadMore() {
    const page = await api.activity(items[items.length - 1].id);
    setMore({ items: [...(more?.items || []), ...page.items], done: page.items.length < 100 });
  }

  return (
    <Screen title="Privacy" subtitle="Everyone and every AI agent that touched your record." refreshing={refreshing}
      onRefresh={async (p) => { setMore(null); await reload(p); }}>
      <Card title="Let AI agents read my record" right={<Switch value={data.aiAccess} onValueChange={toggle} disabled={saving}
        trackColor={{ true: colors.teal, false: '#d0d5dd' }} thumbColor="#fff" />}>
        <Text style={styles.muted}>
          {data.aiAccess
            ? 'On. Doctors may ask the AI care team to review your record, and the AI assistant and Scribe may read it. Every change the AI suggests still needs a person to approve it.'
            : 'Off. AI care team reviews, the AI assistant and the Scribe will refuse to read your record. Your doctors still see it themselves, and ward alarms from your vital signs still work.'}
        </Text>
        {saveError ? <Text style={styles.errorText}>{saveError}</Text> : null}
      </Card>

      <View style={{ flexDirection: 'row', gap: 8 }}>
        {FILTERS.map(([key, label]) => (
          <Pressable key={key} onPress={() => setFilter(key)} style={{
            paddingVertical: 6, paddingHorizontal: 14, borderRadius: 999, borderWidth: 1,
            borderColor: filter === key ? colors.teal : colors.border, backgroundColor: filter === key ? colors.teal : '#fff',
          }}>
            <Text style={{ color: filter === key ? '#fff' : colors.text, fontWeight: '600' }}>{label}</Text>
          </Pressable>
        ))}
      </View>

      <Card>
        {shown.length === 0 ? <Empty>Nothing here yet.</Empty> : shown.map((item, n) => (
          <View key={item.id} style={{ gap: 10 }}>
            {n > 0 ? <View style={styles.divider} /> : null}
            <Item item={item} />
          </View>
        ))}
      </Card>
      {!done ? <Button title="Show older" kind="secondary" onPress={loadMore} /> : null}

      <Text style={[styles.muted, { textAlign: 'center' }]}>
        This list comes from the hospital's audit trail, which records every action. Staff are shown by name and role.
      </Text>
    </Screen>
  );
}
