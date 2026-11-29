import React, { useMemo, useState } from 'react';
import { Image, Modal, Pressable, StyleSheet, Text, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { SafeAreaView } from 'react-native-safe-area-context';
import type { ParentProfileViewV1, ParentStoryRunV1 } from '../../domain/types';
import { IconButton, Notice, PrimaryButton, ScreenScrollView, StepPath, palette, radius, type FlowStage } from '../components/ui';

type Props = {
  profiles: ParentProfileViewV1[];
  selectedProfile: ParentProfileViewV1 | null;
  activeRun: ParentStoryRunV1 | null;
  error: string;
  onStart: () => void;
  onPickFromLibrary?: () => void;
  onManageProfiles: () => void;
  onSelectProfile?: (profile: ParentProfileViewV1) => void;
  onOpenNotifications?: () => void;
  onOpenLessons: () => void;
  onOpenDrawingGuide?: () => void;
  onResumeRun: () => void;
};

const terminalRunStates = new Set(['COMPLETED', 'FAILED', 'ABANDONED', 'DELETE_PENDING', 'DELETED']);

export function HomeScreen({
  profiles,
  selectedProfile,
  activeRun,
  error,
  onStart,
  onPickFromLibrary = onStart,
  onManageProfiles,
  onSelectProfile,
  onOpenNotifications = () => undefined,
  onOpenLessons,
  onOpenDrawingGuide = onStart,
  onResumeRun,
}: Props): React.JSX.Element {
  const [profilePickerVisible, setProfilePickerVisible] = useState(false);
  const visibleRun = activeRun && !terminalRunStates.has(activeRun.run_state) ? activeRun : null;
  const activeRunProfile = visibleRun
    ? profiles.find((profile) => profile.profile_id === visibleRun.parent_profile_id) ?? null
    : null;
  const selectedLabel = selectedProfile?.display_name?.trim() || '';

  return (
    <SafeAreaView edges={['top', 'right', 'left']} style={styles.root}>
      <ScreenScrollView
        style={styles.scroll}
        contentContainerStyle={styles.content}
        showsVerticalScrollIndicator={false}
        keyboardShouldPersistTaps="handled"
      >
        <View style={styles.brandRow}>
          <Image
            source={require('../../../../assets/splash/logo.png')}
            resizeMode="contain"
            style={styles.logo}
            accessibilityLabel="Sketch2Life"
          />
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Mở thông báo"
            hitSlop={8}
            onPress={onOpenNotifications}
            style={({ pressed }) => [styles.round, pressed && styles.pressed]}
          >
            <Ionicons name="notifications-outline" size={22} color={palette.ink} accessible={false} />
          </Pressable>
        </View>

        <Pressable
          accessibilityRole="button"
          accessibilityLabel={selectedLabel ? `Hồ sơ bé ${selectedLabel}. Chọn hồ sơ khác` : 'Chọn hồ sơ của bé'}
          accessibilityHint="Mở danh sách hồ sơ trẻ trong gia đình"
          onPress={() => setProfilePickerVisible(true)}
          style={({ pressed }) => [styles.profileSelector, pressed && styles.pressed]}
        >
          <ProfileAvatar name={selectedLabel} size={30} />
          <Text numberOfLines={1} style={styles.profileName}>{selectedLabel || 'Chọn hồ sơ của bé'}</Text>
          <Ionicons name="chevron-down" size={16} color={palette.violet} accessible={false} />
        </Pressable>

        {error ? <Notice text={error} tone="warning" /> : null}

        <Image
          source={require('../../../../assets/home/home-story-hero.png')}
          resizeMode="cover"
          style={styles.hero}
          accessibilityLabel="Từ nét vẽ đến câu chuyện. Chụp tranh của bé để tạo video riêng."
        />

        <View style={styles.actions}>
          <View style={styles.mainAction}>
            <PrimaryButton icon="camera-outline" label="Chụp tranh" onPress={onStart} />
          </View>
          <IconButton icon="images-outline" label="Chọn ảnh từ thư viện" onPress={onPickFromLibrary} />
        </View>

        {visibleRun ? (
          <ContinueCard
            run={visibleRun}
            childName={activeRunProfile?.display_name ?? ''}
            otherChild={activeRunProfile !== null && activeRunProfile.profile_id !== selectedProfile?.profile_id}
            onPress={onResumeRun}
          />
        ) : null}

        <View style={styles.tiles}>
          <ExploreTile icon="book-outline" title="Bài học" subtitle="Khám phá nội dung được chia sẻ cho gia đình" onPress={onOpenLessons} />
          <ExploreTile icon="pencil-outline" title="Tập vẽ" subtitle="Cùng bé bắt đầu từ những nét đơn giản" onPress={onOpenDrawingGuide} />
        </View>
      </ScreenScrollView>

      <ProfilePickerModal
        visible={profilePickerVisible}
        profiles={profiles}
        selectedProfileId={selectedProfile?.profile_id ?? null}
        onClose={() => setProfilePickerVisible(false)}
        onSelect={(profile) => {
          onSelectProfile?.(profile);
          setProfilePickerVisible(false);
        }}
        onManage={() => {
          setProfilePickerVisible(false);
          onManageProfiles();
        }}
      />
    </SafeAreaView>
  );
}

/** The one thing to continue, and the only card on this screen that casts a shadow. */
function ContinueCard({
  run,
  childName,
  otherChild,
  onPress,
}: {
  run: ParentStoryRunV1;
  childName: string;
  otherChild: boolean;
  onPress: () => void;
}): React.JSX.Element {
  const state = runProgressState(run);
  const title = storyTitle(run);

  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`Tiếp tục ${title}${childName ? ` của ${childName}` : ''}. ${state.label}`}
      onPress={onPress}
      style={({ pressed }) => [styles.continueCard, pressed && styles.pressed]}
    >
      <Image source={require('../../../../assets/home/home-story-hero.png')} resizeMode="cover" style={styles.continueThumb} accessible={false} />
      <View style={styles.continueCopy}>
        <Text numberOfLines={1} style={styles.continueTitle}>{title}</Text>
        {otherChild ? <Text numberOfLines={1} style={styles.continueMeta}>Của {childName}</Text> : null}
        {state.step !== null ? <StepPath stage={state.step} labels={false} /> : null}
        <Text numberOfLines={2} style={styles.runStateText}>{state.label}</Text>
      </View>
      <View style={styles.play}>
        <Ionicons name="play" size={18} color={palette.actionText} accessible={false} />
      </View>
    </Pressable>
  );
}

function ExploreTile({
  icon,
  title,
  subtitle,
  onPress,
}: {
  icon: React.ComponentProps<typeof Ionicons>['name'];
  title: string;
  subtitle: string;
  onPress: () => void;
}): React.JSX.Element {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`${title}. ${subtitle}`}
      onPress={onPress}
      style={({ pressed }) => [styles.tile, pressed && styles.pressed]}
    >
      <Ionicons name={icon} size={26} color={palette.violet} accessible={false} />
      <Text style={styles.tileTitle}>{title}</Text>
    </Pressable>
  );
}

function ProfileAvatar({ name, size }: { name: string; size: number }): React.JSX.Element {
  const initials = useMemo(() => name.trim().slice(0, 1).toLocaleUpperCase('vi-VN'), [name]);
  return (
    <View style={[styles.avatar, { width: size, height: size }]}>
      {initials ? (
        <Text style={[styles.avatarText, size > 32 && styles.avatarTextLarge]}>{initials}</Text>
      ) : (
        <Ionicons name="happy-outline" size={size * 0.6} color={palette.actionText} accessible={false} />
      )}
    </View>
  );
}

function ProfilePickerModal({
  visible,
  profiles,
  selectedProfileId,
  onClose,
  onSelect,
  onManage,
}: {
  visible: boolean;
  profiles: ParentProfileViewV1[];
  selectedProfileId: string | null;
  onClose: () => void;
  onSelect: (profile: ParentProfileViewV1) => void;
  onManage: () => void;
}): React.JSX.Element {
  return (
    <Modal visible={visible} animationType="slide" transparent statusBarTranslucent onRequestClose={onClose}>
      <View style={styles.modalRoot}>
        <Pressable accessibilityRole="button" accessibilityLabel="Đóng chọn hồ sơ" style={styles.modalScrim} onPress={onClose} />
        <SafeAreaView edges={['bottom']} style={styles.profileSheet}>
          <View style={styles.sheetHandle} />
          <View style={styles.sheetTitleRow}>
            <Text style={styles.sheetTitle}>Chọn hồ sơ bé</Text>
            <Pressable accessibilityRole="button" accessibilityLabel="Đóng" onPress={onClose} style={styles.round}>
              <Ionicons name="close" size={22} color={palette.ink} accessible={false} />
            </Pressable>
          </View>
          <View style={styles.profileOptions}>
            {profiles.map((profile) => {
              const selected = profile.profile_id === selectedProfileId;
              return (
                <Pressable
                  key={profile.profile_id}
                  accessibilityRole="button"
                  accessibilityState={{ selected }}
                  accessibilityLabel={`Chọn hồ sơ ${profile.display_name}`}
                  onPress={() => onSelect(profile)}
                  style={({ pressed }) => [styles.profileOption, selected && styles.profileOptionSelected, pressed && styles.pressed]}
                >
                  <ProfileAvatar name={profile.display_name} size={42} />
                  <Text numberOfLines={1} style={styles.profileOptionName}>{profile.display_name}</Text>
                  <Ionicons name={selected ? 'checkmark-circle' : 'ellipse-outline'} size={22} color={selected ? palette.violet : palette.fieldBorder} accessible={false} />
                </Pressable>
              );
            })}
            {!profiles.length ? <Text style={styles.emptyProfiles}>Tạo hồ sơ của bé để bắt đầu.</Text> : null}
          </View>
          <Pressable accessibilityRole="button" onPress={onManage} style={({ pressed }) => [styles.manageProfilesButton, pressed && styles.pressed]}>
            <Ionicons name="people-outline" size={20} color={palette.violet} accessible={false} />
            <Text style={styles.manageProfilesText}>Quản lý hồ sơ</Text>
          </Pressable>
        </SafeAreaView>
      </View>
    </Modal>
  );
}

function storyTitle(run: ParentStoryRunV1): string {
  const story = run.story;
  if (typeof story === 'object' && story !== null && 'title' in story && typeof story.title === 'string' && story.title.trim()) {
    return story.title.trim();
  }
  return run.context_snapshot.topic?.trim() || run.subject_label?.trim() || 'Buổi sáng tạo đang mở';
}

function runProgressState(run: ParentStoryRunV1): { label: string; step: FlowStage | null } {
  if (run.job_state === 'AWAITING_RECONCILIATION') return { label: 'Đang xác minh kết quả', step: null };
  if (run.job_state === 'RUNNING' && run.run_state === 'VIDEO_ADMISSION_PENDING') return { label: 'Đang tạo video', step: 3 };
  if (run.run_state === 'SCRIPT_REVIEW' && run.video?.state === 'SAFETY_BLOCKED'
    && run.video.job?.error_code === 'VIDEO_SAFETY_BLOCKED') {
    return { label: 'Video chưa qua kiểm tra', step: 2 };
  }
  if (run.run_state === 'SAFETY_BLOCKED') return { label: 'Video chưa qua kiểm tra', step: 2 };

  const states: Record<string, { label: string; step: FlowStage | null }> = {
    INPUT_PROCESSING: { label: 'Đang xử lý ảnh tranh', step: 0 },
    INPUT_REVIEW: { label: 'Chờ xem lại ảnh và ý tưởng', step: 0 },
    SUBJECT_REVIEW: { label: 'Chờ xác nhận chủ thể', step: 1 },
    PREPARATION_REVIEW: { label: 'Đang chuẩn bị nội dung', step: 2 },
    SCRIPT_GENERATING: { label: 'Đang tạo câu chuyện', step: 2 },
    SCRIPT_GENERATION_UNKNOWN: { label: 'Đang xác minh câu chuyện', step: 2 },
    SCRIPT_REVIEW: { label: 'Chờ xem lại câu chuyện', step: 2 },
    VIDEO_ADMISSION_PENDING: { label: 'Đang chờ tạo video', step: 3 },
    VIDEO_QUEUED: { label: 'Video đang chờ xử lý', step: 3 },
    VIDEO_GENERATING: { label: 'Đang tạo video', step: 3 },
    VIDEO_SAFETY_VALIDATING: { label: 'Đang kiểm tra video', step: 3 },
    VIDEO_READY: { label: 'Video đã sẵn sàng', step: 3 },
  };
  return states[run.run_state] ?? { label: 'Buổi sáng tạo đang mở', step: null };
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: palette.background },
  scroll: { flex: 1 },
  content: { width: '100%', maxWidth: 520, alignSelf: 'center', paddingHorizontal: 20, paddingTop: 8, paddingBottom: 24, gap: 16 },
  brandRow: { minHeight: 48, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  logo: { width: 124, height: 42 },
  round: { width: 44, height: 44, borderRadius: radius.full, backgroundColor: palette.white, alignItems: 'center', justifyContent: 'center' },
  profileSelector: { alignSelf: 'flex-start', maxWidth: '100%', minHeight: 44, paddingLeft: 7, paddingRight: 14, borderRadius: radius.full, backgroundColor: palette.lavender, flexDirection: 'row', alignItems: 'center', gap: 8 },
  profileName: { flexShrink: 1, color: palette.ink, fontSize: 15, lineHeight: 20, fontWeight: '700' },
  avatar: { borderRadius: radius.full, backgroundColor: palette.violet, alignItems: 'center', justifyContent: 'center' },
  avatarText: { color: palette.actionText, fontSize: 15, fontWeight: '800' },
  avatarTextLarge: { fontSize: 18 },
  hero: { width: '100%', height: 260, borderRadius: radius.m },
  actions: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  mainAction: { flex: 1, minWidth: 0 },
  continueCard: { padding: 12, borderRadius: radius.m, backgroundColor: palette.white, flexDirection: 'row', alignItems: 'center', gap: 12, shadowColor: palette.violetDeep, shadowOffset: { width: 0, height: 6 }, shadowOpacity: 0.1, shadowRadius: 14, elevation: 3 },
  continueThumb: { width: 68, height: 68, borderRadius: radius.s },
  continueCopy: { flex: 1, minWidth: 0, gap: 4 },
  continueTitle: { color: palette.ink, fontSize: 15, lineHeight: 20, fontWeight: '800' },
  continueMeta: { color: palette.muted, fontSize: 13, lineHeight: 18 },
  runStateText: { color: palette.violet, fontSize: 13, lineHeight: 18, fontWeight: '800' },
  play: { width: 44, height: 44, borderRadius: radius.full, backgroundColor: palette.violet, alignItems: 'center', justifyContent: 'center' },
  tiles: { flexDirection: 'row', gap: 12 },
  tile: { flex: 1, minWidth: 0, minHeight: 72, paddingHorizontal: 12, borderRadius: radius.m, backgroundColor: palette.lavender, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 10 },
  tileTitle: { flexShrink: 1, color: palette.ink, fontSize: 15, lineHeight: 20, fontWeight: '800' },
  pressed: { opacity: 0.82 },
  modalRoot: { flex: 1, justifyContent: 'flex-end' },
  modalScrim: { ...StyleSheet.absoluteFillObject, backgroundColor: 'rgba(40,20,81,0.34)' },
  profileSheet: { paddingHorizontal: 20, paddingTop: 10, paddingBottom: 12, borderTopLeftRadius: 20, borderTopRightRadius: 20, backgroundColor: palette.background, gap: 16 },
  sheetHandle: { alignSelf: 'center', width: 38, height: 4, borderRadius: radius.full, backgroundColor: palette.idle },
  sheetTitleRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 12 },
  sheetTitle: { flex: 1, color: palette.ink, fontSize: 18, lineHeight: 24, fontWeight: '800' },
  profileOptions: { gap: 8, maxHeight: 300 },
  profileOption: { minHeight: 62, paddingHorizontal: 12, paddingVertical: 8, borderRadius: radius.s, backgroundColor: palette.white, borderWidth: 2, borderColor: 'transparent', flexDirection: 'row', alignItems: 'center', gap: 12 },
  profileOptionSelected: { borderColor: palette.violet, backgroundColor: palette.lavender },
  profileOptionName: { flex: 1, minWidth: 0, color: palette.ink, fontSize: 15, lineHeight: 20, fontWeight: '800' },
  emptyProfiles: { paddingVertical: 16, color: palette.muted, fontSize: 15, lineHeight: 21, textAlign: 'center' },
  manageProfilesButton: { minHeight: 52, paddingHorizontal: 16, borderRadius: radius.full, backgroundColor: palette.lavender, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8 },
  manageProfilesText: { color: palette.violetDeep, fontSize: 15, lineHeight: 20, fontWeight: '800' },
});
