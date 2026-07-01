import type { KeyboardEvent, ReactNode } from 'react'

import { EmptyState } from './EmptyState'

export interface DataTableColumn<T> {
  id: string
  header: string
  width?: string
  render: (row: T) => ReactNode
}

interface DataTableProps<T> {
  columns: DataTableColumn<T>[]
  rows: T[]
  getRowId: (row: T) => string
  onRowClick?: (row: T) => void
  selectedRowId?: string | null
  emptyTitle: string
  emptyDescription: string
}

export function DataTable<T>({
  columns,
  rows,
  getRowId,
  onRowClick,
  selectedRowId = null,
  emptyTitle,
  emptyDescription,
}: DataTableProps<T>) {
  function handleKeyDown(event: KeyboardEvent<HTMLTableRowElement>, row: T) {
    if (!onRowClick) {
      return
    }

    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      onRowClick(row)
    }
  }

  if (rows.length === 0) {
    return <EmptyState title={emptyTitle} description={emptyDescription} compact />
  }

  return (
    <div className="data-table__wrapper">
      <table className="data-table">
        <colgroup>
          {columns.map((column) => (
            <col key={column.id} style={column.width ? { width: column.width } : undefined} />
          ))}
        </colgroup>
        <thead>
          <tr>
            {columns.map((column) => (
              <th key={column.id}>{column.header}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const rowId = getRowId(row)
            const isInteractive = Boolean(onRowClick)
            const className =
              selectedRowId === rowId ? 'data-table__row data-table__row--selected' : 'data-table__row'

            return (
              <tr
                key={rowId}
                className={isInteractive ? `${className} data-table__row--interactive` : className}
                onClick={isInteractive ? () => onRowClick?.(row) : undefined}
                onKeyDown={isInteractive ? (event) => handleKeyDown(event, row) : undefined}
                tabIndex={isInteractive ? 0 : undefined}
              >
                {columns.map((column) => (
                  <td key={column.id}>{column.render(row)}</td>
                ))}
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}