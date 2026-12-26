import { useSearchParams } from 'react-router'
import { EntityResults } from '../components/EntityCard'
import { SearchControls } from '../components/SearchControls'
import { filtersFromParams, useEntitySearch } from '../search'

export function SearchPage() {
  const [params] = useSearchParams()
  const { data, isPending, error } = useEntitySearch(filtersFromParams(params))
  return (
    <section aria-labelledby="search-title">
      <h1 id="search-title">Search</h1>
      <SearchControls />
      <EntityResults data={data} isPending={isPending} error={error} />
    </section>
  )
}
