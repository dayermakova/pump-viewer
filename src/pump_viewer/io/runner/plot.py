"""Convergence charts: metrics are kept distinct and never fabricated."""
from matplotlib.figure import Figure
from matplotlib.backends.backend_agg import FigureCanvasAgg


def figure(series):
    fig=Figure(figsize=(8, min(12,max(3.2,2.7*len(series)))),layout='constrained')
    if not series:
        ax=fig.add_subplot(111); ax.axis('off')
        ax.text(.5,.5,'No solver convergence records available yet.',ha='center',va='center',transform=ax.transAxes)
    else:
        for i,s in enumerate(series,1):
            ax=fig.add_subplot(len(series),1,i); pts=s['points']; n=len(pts)
            if s['metric']=='outer_dvmax':
                ax.set_ylabel('Max |dependent-variable change|')
                ax.set_xlabel('Outer iteration record (period:step)')
                ax.set_yscale('symlog',linthresh=1e-12)
            else:
                ax.set_ylabel('Reported iterations'); ax.set_xlabel('Listing record (period:step)')
            ax.plot(range(1,n+1),[p['value'] for p in pts],linewidth=1.2)
            # Mark period/time-step transitions, but keep labels readable.
            ticks=[j+1 for j,p in enumerate(pts) if j==0 or (p['kper'],p['kstp'])!=(pts[j-1]['kper'],pts[j-1]['kstp'])]
            ticks=ticks[::max(1,(len(ticks)+9)//10)]
            ax.set_xticks(ticks,[f"{pts[j-1]['kper']}:{pts[j-1]['kstp']}" for j in ticks]); ax.grid(alpha=.22); ax.set_title(s['name'])
    return fig


def save_plot(series,path):
    fig=figure(series); FigureCanvasAgg(fig).print_png(str(path)); fig.clear()


def png_bytes(series):
    from io import BytesIO
    buf=BytesIO(); fig=figure(series); FigureCanvasAgg(fig).print_png(buf); fig.clear()
    return buf.getvalue()
