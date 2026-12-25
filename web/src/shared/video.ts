// 12/25 walk-through video -> room mesh (worker/video_worker.py on 집 PC writes room.video)
export type VideoInfo = { tag?: string; status?: 'sent' | 'processing' | 'merge' | 'done' | 'error'; stage?: string; updated?: string; error?: string };

export function videoInfo(room: unknown): VideoInfo | null {
  return ((room as { video?: VideoInfo } | null | undefined)?.video) ?? null;
}

/** Short card tag, or null when the room has no video / its mesh is there. */
export function videoTag(room: unknown, hasMesh: boolean): { text: string; cls: string } | null {
  const v = videoInfo(room);
  if (!v || (hasMesh && v.status === 'done')) return null;
  if (v.status === 'error') return { text: '영상 처리 실패', cls: 'warn' };
  if (v.status === 'merge') return { text: '합치면 3D 메시', cls: '' };
  if (v.status === 'done') return null;
  return { text: '3D 메시 만드는 중', cls: '' };
}

/** Why the mesh / 3DGS buttons are off for this room (shown when the user taps them). */
export function meshHint(room: unknown, what: 'mesh' | 'gs'): string {
  const v = videoInfo(room);
  if (what === 'gs' && (!v || v.status === 'done')) {
    return '3DGS(사진 같은 보기)는 따로 만드는 선택 기능이에요. 이 방에는 아직 없어요. 만들려면 시간이 많이 걸려요.';
  }
  if (!v) return '이 방은 360 영상 없이 사진으로만 만들어서 3D 메시가 없어요. 사진을 찍을 때 방 안을 걸으며 360 영상도 찍어 가져오면 생겨요.';
  if (v.status === 'done') return '이 지점의 3D 메시는 합친 방에 붙였어요. [내 공간]에서 합친 방을 열어 주세요.';
  if (v.status === 'error') return `영상 처리에 실패했어요 (${v.error ?? '이유 모름'}). 집 PC 영상 작업자 창을 확인해 주세요.`;
  if (v.status === 'merge') return '지점이 여러 개예요. [모양 확인] → [지점 합치기]로 합친 방을 저장하면, 그 방에 3D 메시를 붙여요.';
  if (v.status === 'sent') return '영상을 집 PC로 보내는 중이에요. 도착하면 바로 3D 메시를 만들기 시작해요.';
  return `집 PC에서 3D 메시를 만드는 중이에요: ${v.stage ?? ''}. 영상 길이에 따라 수십 분 걸려요.`;
}
