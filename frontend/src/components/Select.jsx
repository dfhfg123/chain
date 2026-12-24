import React, { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Check, ChevronDown } from 'lucide-react'
import { cx } from './Ui'

function normalizeOptions(options) {
  return (options || []).map((o) => {
    if (o !== null && typeof o === 'object' && !Array.isArray(o)) {
      return {
        value: o.value,
        label: o.label === undefined || o.label === null ? String(o.value ?? '') : String(o.label),
        hint: o.hint,
        disabled: !!o.disabled,
      }
    }
    return { value: o, label: String(o), disabled: false }
  })
}

function sameValue(a, b) {
  if (a === b) return true
  if (a === null || a === undefined || b === null || b === undefined) return false
  return String(a) === String(b)
}

/**
 * 受控自定义下拉选择器。
 * 用法与原生 select 接近：<Select value={v} onChange={(value) => set(v)} options={[{ value, label }]} />
 * options 支持字符串 / 数字，或 { value, label, hint, disabled } 对象。
 */
export default function Select({
  value,
  onChange,
  options = [],
  placeholder = '请选择',
  disabled = false,
  className = '',
  menuClassName = '',
  ariaLabel,
  id,
  title,
}) {
  const autoId = useId()
  const selectId = id || `select-${autoId}`
  const triggerRef = useRef(null)
  const menuRef = useRef(null)
  const [open, setOpen] = useState(false)
  const [activeIndex, setActiveIndex] = useState(-1)
  const [menuStyle, setMenuStyle] = useState({ position: 'fixed', top: 0, left: 0, width: 180, maxHeight: 300 })

  const opts = useMemo(() => normalizeOptions(options), [options])
  const current = useMemo(() => opts.find((o) => sameValue(o.value, value)), [opts, value])
  const isEmpty = value === '' || value === null || value === undefined
  const displayLabel = current ? current.label : (isEmpty ? placeholder : String(value))
  const hasValue = !!current && !current.disabled

  const enabledIndexes = useMemo(() => opts.map((o, i) => (o.disabled ? -1 : i)).filter((i) => i >= 0), [opts])

  const reposition = useCallback(() => {
    const trigger = triggerRef.current
    if (!trigger) return
    const rect = trigger.getBoundingClientRect()
    const gap = 6
    const margin = 8
    const viewportW = window.innerWidth
    const viewportH = window.innerHeight
    const menuWidth = Math.max(rect.width, 140)
    const left = Math.max(margin, Math.min(rect.left, viewportW - menuWidth - margin))
    const estimatedHeight = Math.min(320, Math.max(44, opts.length * 38 + 10))
    const spaceBelow = viewportH - rect.bottom - gap - margin
    const spaceAbove = rect.top - gap - margin
    const openAbove = spaceBelow < estimatedHeight && spaceAbove > spaceBelow
    const maxHeight = Math.max(120, Math.floor(openAbove ? spaceAbove : spaceBelow))
    const style = {
      position: 'fixed',
      left,
      width: menuWidth,
      maxHeight: Math.min(320, maxHeight),
      zIndex: 1200,
    }
    if (openAbove) style.bottom = Math.max(margin, viewportH - rect.top + gap)
    else style.top = Math.min(viewportH - margin, rect.bottom + gap)
    setMenuStyle(style)
  }, [opts.length])

  const openMenu = useCallback(() => {
    if (disabled) return
    const selected = opts.findIndex((o) => sameValue(o.value, value) && !o.disabled)
    const first = enabledIndexes[0] ?? -1
    setActiveIndex(selected >= 0 ? selected : first)
    setOpen(true)
  }, [disabled, opts, value, enabledIndexes])

  const closeMenu = useCallback((focusTrigger = false) => {
    setOpen(false)
    setActiveIndex(-1)
    if (focusTrigger) triggerRef.current?.focus()
  }, [])

  const choose = useCallback((option) => {
    if (!option || option.disabled) return
    onChange?.(option.value)
    closeMenu(true)
  }, [onChange, closeMenu])

  useLayoutEffect(() => {
    if (!open) return
    reposition()
  }, [open, reposition])

  useEffect(() => {
    if (!open) return undefined
    const onPointerDown = (e) => {
      if (triggerRef.current?.contains(e.target)) return
      if (menuRef.current?.contains(e.target)) return
      closeMenu(false)
    }
    const onScrollOrResize = (e) => {
      if (menuRef.current && e?.target instanceof Node && menuRef.current.contains(e.target)) return
      reposition()
    }
    const onKeyDown = (e) => {
      if (e.key === 'Escape') { e.preventDefault(); closeMenu(true); return }
      if (e.key === 'Tab') { closeMenu(false); return }
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault()
        if (!enabledIndexes.length) return
        const pos = enabledIndexes.indexOf(activeIndex)
        const nextPos = e.key === 'ArrowDown'
          ? (pos < 0 ? 0 : (pos + 1) % enabledIndexes.length)
          : (pos < 0 ? enabledIndexes.length - 1 : (pos - 1 + enabledIndexes.length) % enabledIndexes.length)
        setActiveIndex(enabledIndexes[nextPos])
        return
      }
      if (e.key === 'Home') {
        e.preventDefault()
        if (enabledIndexes.length) setActiveIndex(enabledIndexes[0])
        return
      }
      if (e.key === 'End') {
        e.preventDefault()
        if (enabledIndexes.length) setActiveIndex(enabledIndexes[enabledIndexes.length - 1])
        return
      }
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault()
        if (activeIndex >= 0) choose(opts[activeIndex])
        else if (enabledIndexes.length) choose(opts[enabledIndexes[0]])
      }
    }
    document.addEventListener('mousedown', onPointerDown)
    window.addEventListener('resize', onScrollOrResize)
    window.addEventListener('scroll', onScrollOrResize, true)
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('mousedown', onPointerDown)
      window.removeEventListener('resize', onScrollOrResize)
      window.removeEventListener('scroll', onScrollOrResize, true)
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [open, enabledIndexes, activeIndex, opts, choose, closeMenu, reposition])

  useEffect(() => {
    if (!open) return
    const el = menuRef.current?.querySelector(`[data-option-index="${activeIndex}"]`)
    el?.scrollIntoView({ block: 'nearest' })
  }, [open, activeIndex])

  const menu = open ? createPortal(
    <div
      ref={menuRef}
      className={cx('select-menu', menuClassName)}
      style={menuStyle}
      role="listbox"
      aria-labelledby={selectId}
    >
      {opts.length === 0 ? (
        <div className="select-empty">暂无可选项</div>
      ) : opts.map((o, i) => {
        const selected = sameValue(o.value, value)
        const active = i === activeIndex
        return (
          <button
            key={`${String(o.value)}-${i}`}
            type="button"
            role="option"
            aria-selected={selected}
            disabled={o.disabled}
            data-option-index={i}
            className={cx('select-option', selected && 'selected', active && 'active', o.disabled && 'disabled')}
            onMouseEnter={() => { if (!o.disabled) setActiveIndex(i) }}
            onClick={() => choose(o)}
            title={o.hint || o.label}
          >
            <span className="select-option-label">
              <b>{o.label}</b>
              {o.hint && <small>{o.hint}</small>}
            </span>
            <Check size={15} className={cx('select-check', selected && 'show')} />
          </button>
        )
      })}
    </div>,
    document.body,
  ) : null

  return (
    <div className={cx('select', open && 'open', disabled && 'disabled', className)}>
      <button
        ref={triggerRef}
        id={selectId}
        type="button"
        className="select-trigger"
        role="combobox"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={ariaLabel}
        title={title ?? (current ? current.label : displayLabel)}
        disabled={disabled}
        onClick={() => {
          if (disabled) return
          if (open) closeMenu(false)
          else openMenu()
        }}
        onKeyDown={(e) => {
          if (disabled) return
          if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
            e.preventDefault()
            if (open) {
              const pos = enabledIndexes.indexOf(activeIndex)
              const nextPos = e.key === 'ArrowDown'
                ? (pos < 0 ? 0 : (pos + 1) % enabledIndexes.length)
                : (pos < 0 ? enabledIndexes.length - 1 : (pos - 1 + enabledIndexes.length) % enabledIndexes.length)
              if (enabledIndexes.length) setActiveIndex(enabledIndexes[nextPos])
            } else openMenu()
          } else if (e.key === 'Enter' || e.key === ' ') {
            if (!open) { e.preventDefault(); openMenu() }
          } else if (e.key === 'Escape' && open) {
            e.preventDefault(); closeMenu(false)
          }
        }}
      >
        <span className={cx('select-value', !hasValue && 'placeholder')}>{displayLabel}</span>
        <ChevronDown size={15} className="select-caret" />
      </button>
      {menu}
    </div>
  )
}
