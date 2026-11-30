import { ArrowDown, ArrowUp, ArrowUpDown } from 'lucide-react'
import { cn } from '@/lib/utils'
import { InfoTip } from '@/components/common/InfoTip'

// A column header that sorts the table (fix 66): click to sort by it, again
// to turn it around. `first` is its first way: 'asc' for names, 'desc' for
// "most first" numbers.
export function SortTh({ col, sort, onSort, first = 'desc', right = false, help, className, children }) {
  const on = sort?.key === col
  const Icon = !on ? ArrowUpDown : sort.dir === 'asc' ? ArrowUp : ArrowDown
  return (
    <th aria-sort={on ? (sort.dir === 'asc' ? 'ascending' : 'descending') : 'none'}
        className={cn('font-medium', right ? 'text-right' : 'text-left', className)}>
      <span className={cn('inline-flex items-center gap-1', right && 'justify-end')}>
        <button type="button" onClick={() => onSort(col, first)}
                className={cn('inline-flex items-center gap-1 hover:text-foreground', on && 'text-foreground')}>
          {children}
          <Icon className={cn('h-3 w-3', !on && 'opacity-40')} aria-hidden="true" />
        </button>
        {help && <InfoTip label={`What "${children}" means`}>{help}</InfoTip>}
      </span>
    </th>
  )
}
