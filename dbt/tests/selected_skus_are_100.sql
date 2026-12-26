-- Falla si no hay exactamente 50 productos por nivel de rotación.

select
    count(*) filter (where rotation = 'high') as high,
    count(*) filter (where rotation = 'medium') as medium
from {{ ref('selected_skus') }}
having high <> 50 or medium <> 50