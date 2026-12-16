import { FileClock, Layers, LockKeyhole, ShieldCheck, TriangleAlert } from '@lucide/vue'
import type { Risk, RiskLevel } from './model'

export const riskOrder: RiskLevel[] = ['safe', 'caution', 'danger', 'protected']
export const risk = {
  safe: { title: '安全', name: '可重建缓存', note: '可以重新生成，清理后首次使用可能需要下载。', icon: ShieldCheck },
  caution: { title: '谨慎', name: '历史日志', note: '排查问题时可能还需要，确认不用了再清理。', icon: FileClock },
  danger: { title: '高风险', name: '工作文件', note: '可能有唯一的源码或素材，核对后才能手动清理。', icon: TriangleAlert },
  protected: { title: '已保护', name: '会话与其他数据', note: '保留会话、配置、交付物和无法确认用途的文件。', icon: LockKeyhole },
  mixed: { title: '多种风险', name: '混合目录', note: '此目录包含不同风险等级的文件。', icon: Layers },
} satisfies Record<Risk, { title: string, name: string, note: string, icon: typeof FileClock }>
