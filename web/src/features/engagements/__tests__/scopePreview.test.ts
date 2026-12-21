import { describe, expect, it } from 'vitest'

import {
  appendScopeHosts,
  extractScopeHosts,
  isIpHost,
} from '@/features/engagements/scopePreview'

describe('extractScopeHosts 白名单纯解析（镜像后端 _extract_hosts）', () => {
  it('按 URL → IPv4 → 域名顺序提取并去重', () => {
    const text = [
      '请评估 https://cggl.example.edu.cn/login 与 http://10.1.2.3:8080/a',
      '另外关注 shop.example.edu.cn 的订单接口。',
    ].join('\n')
    expect(extractScopeHosts(text)).toEqual([
      'cggl.example.edu.cn',
      '10.1.2.3',
      'shop.example.edu.cn',
    ])
  })

  it('忽略邮箱地址中的域名，URL host 统一小写并去掉尾部点', () => {
    expect(
      extractScopeHosts('联系 user@example.com，入口 HTTPS://Portal.Example.COM./login'),
    ).toEqual(['portal.example.com'])
  })

  it('URL 尾随中文标点/句号会被剔除', () => {
    expect(extractScopeHosts('访问 https://api.example.com/v1。')).toEqual([
      'api.example.com',
    ])
    expect(extractScopeHosts('访问 https://api.example.com/v1,。')).toEqual([
      'api.example.com',
    ])
  })

  it('大小写与重复主机仅保留首个（按发现顺序）', () => {
    const text = 'HTTPS://Shop.Example.com/a shop.example.com SHOP.EXAMPLE.COM 10.1.2.3 10.1.2.3'
    expect(extractScopeHosts(text)).toEqual(['shop.example.com', '10.1.2.3'])
  })

  it('无主机文本返回空数组', () => {
    expect(extractScopeHosts('仅测试业务系统')).toEqual([])
    expect(extractScopeHosts('重点排查登录与订单导出接口')).toEqual([])
    expect(extractScopeHosts('')).toEqual([])
  })

  it('非法 IPv4 不纳入（999.1.1.1 / 10.0.0.256 / 前导零）', () => {
    expect(extractScopeHosts('目标 999.1.1.1 与 10.0.0.256')).toEqual([])
    expect(extractScopeHosts('目标 010.1.2.3')).toEqual([])
    expect(extractScopeHosts('合法网段 192.168.1.10')).toEqual(['192.168.1.10'])
  })

  it('isIpHost 区分精确 IP 与域名通配', () => {
    expect(isIpHost('10.1.2.3')).toBe(true)
    expect(isIpHost('::1')).toBe(true)
    expect(isIpHost('shop.example.edu.cn')).toBe(false)
  })
})

describe('appendScopeHosts 追加白名单主机', () => {
  it('空白目标直接按行写入主机', () => {
    expect(appendScopeHosts('', ['cggl.ywicc.edu.cn'])).toBe('cggl.ywicc.edu.cn')
    expect(appendScopeHosts('   \n ', ['a.example.com', 'b.example.com'])).toBe(
      'a.example.com\nb.example.com',
    )
  })

  it('保留原文本并去掉尾部空白后按行追加新主机', () => {
    expect(appendScopeHosts('仅测试业务系统  \n\n', ['cggl.ywicc.edu.cn'])).toBe(
      '仅测试业务系统\ncggl.ywicc.edu.cn',
    )
  })

  it('已覆盖的主机不重复追加（按提取结果判断）', () => {
    const target = '已知入口 https://shop.example.com/login'
    expect(appendScopeHosts(target, ['SHOP.EXAMPLE.COM', 'shop.example.com'])).toBe(target)
    expect(appendScopeHosts(target, ['shop.example.com', 'api.example.com'])).toBe(
      `${target}\napi.example.com`,
    )
  })
})
