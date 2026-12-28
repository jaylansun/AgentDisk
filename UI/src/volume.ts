import {
  AppWindow, Archive, Boxes, CodeXml, Database, Download, File, FileArchive, FileText, Film,
  Folder, HardDrive, HardDriveDownload, Image, Laptop, Monitor, ScrollText, Trash2, Users,
} from '@lucide/vue'
import type { DiskCategory, DiskTopic } from './model'

export type DiskLanding = 'usage' | 'folders' | 'largest' | 'cleanup' | DiskTopic | { category: DiskCategory }
export const categories = {
  downloads: { title: '下载', icon: Download, tone: '#1782ef' },
  desktop: { title: '桌面', icon: Monitor, tone: '#5292d3' },
  documents: { title: '文稿', icon: FileText, tone: '#0aa895' },
  personal: { title: '其他个人文件', icon: Folder, tone: '#2998b6' },
  media: { title: '图片、音乐与影片', icon: Image, tone: '#e29227' },
  apps: { title: '应用程序', icon: AppWindow, tone: '#8259e7' },
  library: { title: '资源库与应用数据', icon: Database, tone: '#5573d9' },
  agent: { title: 'Agent 数据', icon: Boxes, tone: '#0abacf' },
  cache: { title: '用户缓存', icon: Archive, tone: '#2baf75' },
  developer: { title: '开发工具', icon: CodeXml, tone: '#ad62bf' },
  logs: { title: '日志', icon: ScrollText, tone: '#b79253' },
  users: { title: '其他用户与共享目录', icon: Users, tone: '#6b859a' },
  system: { title: '系统与其他目录', icon: Laptop, tone: '#8291a6' },
  trash: { title: '废纸篓', icon: Trash2, tone: '#8c8c92' },
} satisfies Record<DiskCategory, { title: string, icon: typeof File, tone: string }>

export const topics = {
  installers: { title: '安装包与磁盘镜像', icon: HardDriveDownload, tone: '#1782ef',
    note: '确认已经安装，且无需保留安装文件。' },
  archives: { title: '压缩包', icon: FileArchive, tone: '#0aa895',
    note: '确认已解压或有备份，避免移走唯一副本。' },
  videos: { title: '视频文件', icon: Film, tone: '#ad62bf',
    note: '先在 Finder 中核对视频内容和用途。' },
  cache: { title: '应用缓存', icon: Archive, tone: '#2baf75',
    note: '按应用核对，建议先退出应用。部分离线内容可能需要重新下载。' },
  build: { title: '开发缓存与构建产物', icon: CodeXml, tone: '#8259e7',
    note: '先停止构建，后续可能需要重新编译或下载依赖。' },
  logs: { title: '历史日志', icon: ScrollText, tone: '#b79253',
    note: '不再需要排查问题时再清理。' },
  personal: { title: '其他个人文件', icon: HardDrive, tone: '#2998b6',
    note: '可能包含文稿、图片或代码，仅勾选确认不再需要的文件。' },
} satisfies Record<DiskTopic, { title: string, note: string, icon: typeof File, tone: string }>

export function grouped(topic: string) {
  return topic === 'cache' || topic === 'build' || topic === 'logs'
}
